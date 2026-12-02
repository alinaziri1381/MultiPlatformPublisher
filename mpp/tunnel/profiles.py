"""Saved tunnel profiles (VLESS / VMess / Trojan) and their lifecycle.

The URI is a secret: it is encrypted before it reaches the database, and the
copy the core actually reads lives in ``config/proxy/`` (owner-only, git
ignored). Every screen and API response shows the protocol, host, port and
status — never the URI, the UUID or the password inside it.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.parse
from collections.abc import Callable
from typing import Any

from ..database.models import TunnelProfile
from . import store
from .core import TunnelManager
from .importer import import_tunnel_config
from .probe import run_test

SUPPORTED = ("vless", "vmess", "trojan")


class TunnelProfileError(ValueError):
    """Owner-facing validation error."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode())


def _vmess_host_port(uri: str) -> tuple[str | None, int | None, str | None, bool]:
    """A vmess:// URI carries base64 JSON with the real endpoint."""
    try:
        payload = json.loads(base64.b64decode(uri.split("://", 1)[1]).decode("utf-8"))
    except (ValueError, IndexError, UnicodeDecodeError):
        return None, None, None, False
    host = str(payload.get("add") or "") or None
    try:
        port = int(payload.get("port") or 0) or None
    except (TypeError, ValueError):
        port = None
    return host, port, str(payload.get("net") or "") or None, str(payload.get("tls") or "") == "tls"


def parse_endpoint(uri: str, protocol: str) -> tuple[str | None, int | None, str | None, bool]:
    """(host, port, transport, tls) without ever exposing the secret parts."""
    if protocol == "vmess":
        return _vmess_host_port(uri)
    parsed = urllib.parse.urlparse(uri)
    host = parsed.hostname
    try:
        port = parsed.port
    except ValueError:
        port = None
    query = urllib.parse.parse_qs(parsed.query)
    transport = (query.get("type") or query.get("net") or [""])[0] or None
    security = (query.get("security") or query.get("tls") or [""])[0]
    return host, port, transport, security in {"tls", "reality", "true"}


class TunnelProfileService:
    def __init__(self, config, db, crypto, state=None, manager: TunnelManager | None = None,
                 tester: Callable[[Any], dict[str, Any]] | None = None) -> None:
        self.config = config
        self.db = db
        self.crypto = crypto
        self.state = state
        self.manager = manager or TunnelManager(config)
        self.tester = tester or run_test

    # ------------------------------------------------------------------ utils

    def _audit(self, action: str, target: Any, detail: dict[str, Any] | None = None,
               actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "tunnel_profile", target, detail or {})

    def _aad(self, name: str) -> bytes:
        return f"tunnel:{name}".encode()

    def _row(self, profile: TunnelProfile) -> dict[str, Any]:
        return {
            "id": int(profile.id),
            "name": profile.name,
            "protocol": profile.protocol,
            "server_host": profile.server_host,
            "server_port": profile.server_port,
            "transport": profile.transport,
            "tls_enabled": bool(profile.tls_enabled),
            "is_active": bool(profile.is_active),
            "auto_connect": bool(profile.auto_connect),
            "last_ping_ms": profile.last_ping_ms,
            "last_status": profile.last_status,
            "last_error": profile.last_error or "",
            "updated_at": profile.updated_at,
        }

    def _validate_uri(self, uri: str) -> tuple[str, str | None, int | None, str | None, bool]:
        uri = (uri or "").strip()
        if not uri:
            raise TunnelProfileError("رشتهٔ تونل خالی است")
        if len(uri) > 4096:
            raise TunnelProfileError("رشتهٔ تونل بیش از حد بلند است (حداکثر ۴۰۹۶ نویسه)")
        if any(ord(char) < 32 or ord(char) == 127 for char in uri):
            # A newline or control character could break out of a generated
            # line; a share link never legitimately contains one.
            raise TunnelProfileError("رشتهٔ تونل شامل کاراکتر کنترل یا خط جدید است")
        protocol = store.detect_kind(uri)
        if protocol not in SUPPORTED:
            raise TunnelProfileError(
                "فقط vless:// و vmess:// و trojan:// پشتیبانی می‌شوند"
            )
        host, port, transport, tls = parse_endpoint(uri, protocol)
        if not host:
            raise TunnelProfileError("آدرس سرور در رشتهٔ تونل پیدا نشد")
        if protocol in ("vless", "trojan"):
            identifier = urllib.parse.unquote(
                urllib.parse.urlparse(uri).username or ""
            ).strip()
            if not identifier:
                raise TunnelProfileError("شناسه/رمز کاربر در رشتهٔ تونل پیدا نشد")
        return protocol, host, port, transport, tls

    def _uri_of(self, profile: TunnelProfile) -> str:
        try:
            return self.crypto.decrypt_text(
                _unb64(profile.uri_secret_ref), aad=self._aad(profile.name)
            )
        except Exception as exc:  # a corrupt row must not crash a screen
            raise TunnelProfileError("رمزگشایی رشتهٔ تونل ممکن نشد") from exc

    # ------------------------------------------------------------------ reads

    def list_profiles(self) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = session.query(TunnelProfile).order_by(TunnelProfile.id).all()
            return [self._row(row) for row in rows]

    def active_profile(self) -> dict[str, Any] | None:
        with self.db.session() as session:
            row = (
                session.query(TunnelProfile)
                .filter(TunnelProfile.is_active.is_(True))
                .order_by(TunnelProfile.id)
                .first()
            )
            return self._row(row) if row is not None else None

    # ----------------------------------------------------------------- writes

    def save(self, name: str, uri: str, *, auto_connect: bool = True,
             set_active: bool = True, actor: str = "manager") -> dict[str, Any]:
        protocol, host, port, transport, tls = self._validate_uri(uri)
        name = re.sub(r"\s+", " ", (name or "").strip())[:128] or f"{protocol} {host}"
        ciphertext = _b64(self.crypto.encrypt_text(uri.strip(), aad=self._aad(name)))
        with self.db.session() as session:
            profile = TunnelProfile(
                name=name,
                protocol=protocol,
                uri_secret_ref=ciphertext,
                server_host=host,
                server_port=port,
                transport=transport,
                tls_enabled=tls,
                auto_connect=bool(auto_connect),
                is_active=False,
                last_status="disconnected",
            )
            session.add(profile)
            session.flush()
            profile_id = int(profile.id)
            if set_active:
                session.query(TunnelProfile).filter(
                    TunnelProfile.id != profile_id
                ).update({TunnelProfile.is_active: False})
                profile.is_active = True
            row = self._row(profile)
            session.commit()
        self._audit("tunnel_profile_saved", profile_id,
                    {"name": name, "protocol": protocol, "host": host, "port": port},
                    actor=actor)
        return row

    @staticmethod
    def _fragment_name(uri: str) -> str:
        """The human label after ``#`` in a share link (vmess has none)."""
        try:
            fragment = urllib.parse.urlparse(uri).fragment
        except ValueError:
            return ""
        return urllib.parse.unquote(fragment).strip()[:128]

    def import_many(self, text: str, *, actor: str = "manager") -> dict[str, Any]:
        """Save every share link in a pasted block; one bad line never stops it.

        Nothing is connected here: the owner reviews the table and presses
        connect. The first profile becomes active only when none is active yet.
        """
        imported: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        active = self.active_profile()
        lines = (text or "").splitlines()
        if len(lines) > 100:
            lines = lines[:100]
        for number, line in enumerate(lines, start=1):
            uri = line.strip()
            if not uri or uri.startswith("#"):
                continue
            try:
                row = self.save(
                    self._fragment_name(uri), uri,
                    auto_connect=False, set_active=active is None, actor=actor,
                )
            except (TunnelProfileError, ValueError) as exc:
                errors.append({"line": number, "error": str(exc)})
                continue
            imported.append(row)
            if active is None:
                active = row
        return {
            "imported": imported,
            "errors": errors,
            "total": len(imported) + len(errors),
            "active_id": (active or {}).get("id"),
        }

    def update(self, profile_id: int, *, name: str | None = None, uri: str | None = None,
               auto_connect: bool | None = None, actor: str = "manager") -> dict[str, Any]:
        with self.db.session() as session:
            profile = session.get(TunnelProfile, int(profile_id))
            if profile is None:
                raise TunnelProfileError("پروفایل تونل پیدا نشد")
            previous = {"name": profile.name, "auto_connect": bool(profile.auto_connect)}
            if name:
                profile.name = name.strip()[:128]
            if uri:
                protocol, host, port, transport, tls = self._validate_uri(uri)
                profile.protocol = protocol
                profile.server_host = host
                profile.server_port = port
                profile.transport = transport
                profile.tls_enabled = tls
                profile.uri_secret_ref = _b64(
                    self.crypto.encrypt_text(uri.strip(), aad=self._aad(profile.name))
                )
            if auto_connect is not None:
                profile.auto_connect = bool(auto_connect)
            row = self._row(profile)
            session.commit()
        self._audit("tunnel_profile_updated", profile_id,
                    {"previous": previous, "now": {"name": row["name"],
                                                   "auto_connect": row["auto_connect"]}},
                    actor=actor)
        return row

    def delete(self, profile_id: int, *, actor: str = "manager") -> bool:
        with self.db.session() as session:
            profile = session.get(TunnelProfile, int(profile_id))
            if profile is None:
                return False
            name = profile.name
            was_active = bool(profile.is_active)
            session.delete(profile)
            session.commit()
        if was_active:
            self.disconnect()
        self._audit("tunnel_profile_deleted", profile_id, {"name": name}, actor=actor)
        return True

    def select_active(self, profile_id: int, *, actor: str = "manager") -> dict[str, Any]:
        with self.db.session() as session:
            profile = session.get(TunnelProfile, int(profile_id))
            if profile is None:
                raise TunnelProfileError("پروفایل تونل پیدا نشد")
            session.query(TunnelProfile).update({TunnelProfile.is_active: False})
            profile.is_active = True
            row = self._row(profile)
            session.commit()
        self._audit("tunnel_profile_active", profile_id, {"name": row["name"]}, actor=actor)
        return row

    # --------------------------------------------------------------- lifecycle

    def _active_row(self) -> TunnelProfile:
        with self.db.session() as session:
            profile = (
                session.query(TunnelProfile)
                .filter(TunnelProfile.is_active.is_(True))
                .order_by(TunnelProfile.id)
                .first()
            )
            if profile is None:
                raise TunnelProfileError("هیچ پروفایل فعالی انتخاب نشده است")
            session.expunge(profile)
            return profile

    def connect_active(self, *, actor: str = "manager") -> dict[str, Any]:
        profile = self._active_row()
        uri = self._uri_of(profile)
        imported = import_tunnel_config(self.config, uri, kind_hint=profile.protocol)
        if not imported.get("ok"):
            self._set_status(profile.id, "error", str(imported.get("error") or "")[:512])
            raise TunnelProfileError(str(imported.get("error") or "import failed"))
        started = self.manager.start()
        ok = bool(started.get("ok")) or bool(started.get("listener_ready"))
        self._set_status(
            profile.id,
            "connected" if ok else "error",
            "" if ok else str(started.get("error") or "")[:512],
        )
        self._audit("tunnel_connected", profile.id,
                    {"ok": ok, "listener": f"{self.config.proxy.host}:{self.config.proxy.socks_port}"},
                    actor=actor)
        return {"ok": ok, "profile": profile.name, "status": started}

    def disconnect(self, *, actor: str = "manager") -> dict[str, Any]:
        stopped = self.manager.stop()
        with self.db.session() as session:
            session.query(TunnelProfile).update(
                {TunnelProfile.last_status: "disconnected", TunnelProfile.last_error: None}
            )
            session.commit()
        self._audit("tunnel_disconnected", "active", {"ok": bool(stopped.get("ok", True))},
                    actor=actor)
        return {"ok": True, "status": stopped}

    def test_active(self, *, actor: str = "manager") -> dict[str, Any]:
        profile = self._active_row()
        payload = self.tester(self.config)
        bot = (payload or {}).get("bot_api") or {}
        ping = (payload or {}).get("user_account") or {}
        latency = bot.get("ms") or ping.get("ms")
        ok = bool(bot.get("ok") or ping.get("ok"))
        with self.db.session() as session:
            row = session.get(TunnelProfile, int(profile.id))
            if row is not None:
                row.last_ping_ms = int(latency) if isinstance(latency, (int, float)) else None
                row.last_status = "connected" if ok else "error"
                row.last_error = None if ok else "telegram unreachable through the tunnel"
                session.commit()
        self._audit("tunnel_tested", profile.id, {"ok": ok}, actor=actor)
        return {
            "ok": ok,
            "profile": profile.name,
            "latency_ms": latency,
            "listener_ready": bool((payload or {}).get("listener_ready")),
            "error": "" if ok else "telegram unreachable through the tunnel",
        }

    def _set_status(self, profile_id: int, status: str, error: str = "") -> None:
        with self.db.session() as session:
            row = session.get(TunnelProfile, int(profile_id))
            if row is None:
                return
            row.last_status = status
            row.last_error = error or None
            session.commit()

    def import_owner_tunnel_file(self) -> dict[str, Any] | None:
        """Import ``config/proxy/owner-tunnel.txt`` once, as the active profile."""
        path = store.proxy_store_dir(self.config) / "owner-tunnel.txt"
        if not path.is_file():
            return None
        with self.db.session() as session:
            if session.query(TunnelProfile).count():
                return None
        text = path.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            return None
        try:
            return self.save("تونل مالک (owner-tunnel.txt)", text, auto_connect=True,
                             set_active=True, actor="system")
        except TunnelProfileError:
            return None
