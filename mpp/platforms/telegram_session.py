"""Personal Telegram account session (Telethon).

This is the login layer for PERSONAL sending mode. It is deliberately separate
from `telegram_joiner`: the joiner joins chats once, while this module owns the
long-lived session that a personal account uses to read a source and forward
posts to groups.

Hard requirement: MTProto needs an `api_id`/`api_hash` pair issued for an
application registered at https://my.telegram.org. A phone number and a login
code are not enough, and this module never invents or reuses third-party
credentials. Without the pair it fails closed with `SessionNotConfigured`.

Secrets policy: the phone number, the login code, the two-step password and the
api_hash are never written to logs or printed. Only the account id, display name
and username are reported.
"""

from __future__ import annotations

import asyncio
import getpass
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import AppConfig

log = logging.getLogger(__name__)


class SessionNotConfigured(RuntimeError):
    """api_id/api_hash are missing: no session can be created or opened."""


@dataclass(frozen=True)
class SessionStatus:
    configured: bool
    session_exists: bool
    path: str
    authorized: bool | None = None
    account_id: int | None = None
    name: str = ""
    username: str = ""
    phone_masked: str = ""
    error: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.configured and self.session_exists and self.authorized)


def session_file(config: AppConfig) -> Path:
    raw = Path(str(config.telegram.user_session_path or "data/user.session"))
    return raw if raw.is_absolute() else (config.root / raw)


def is_configured(config: AppConfig) -> bool:
    return bool(config.telegram.api_id and config.telegram.api_hash)


def _require_config(config: AppConfig) -> tuple[int, str]:
    tg = config.telegram
    if not tg.api_id or not tg.api_hash:
        raise SessionNotConfigured(
            "telegram api_id/api_hash are not configured; "
            "register an app at https://my.telegram.org -> API development tools "
            "and set api_id/api_hash under [telegram] in config/settings.toml "
            "(or MPP_TELEGRAM_API_ID / MPP_TELEGRAM_API_HASH)"
        )
    return int(tg.api_id), str(tg.api_hash)


def mask_phone(value: str) -> str:
    """Show just enough of a phone number to recognise it, never all of it."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit() or ch == "+")
    if len(digits) < 6:
        return "***" if digits else ""
    return f"{digits[:4]}***{digits[-2:]}"


def telethon_transport(config: AppConfig) -> tuple[Any, Any]:
    """Resolve Telethon's ``(proxy, connection)`` from the one tunnel setting.

    A SOCKS5/HTTP listener is passed as a URL; an imported MTProto proxy needs
    Telethon's MTProxy transport. If a required tunnel has no usable endpoint,
    this refuses instead of silently connecting directly (fail closed).
    """
    proxy_cfg = getattr(config, "proxy", None)
    kind = str(getattr(proxy_cfg, "kind", "") or "")
    required = bool(getattr(proxy_cfg, "enabled", False) and getattr(proxy_cfg, "required", False))
    proxy: Any = (config.telegram.proxy_url or "").strip() or None
    connection = None
    if kind == "mtproto":
        from ..tunnel.store import mtproto_endpoint

        endpoint = mtproto_endpoint(config)
        if endpoint is None:
            if required:
                raise SessionNotConfigured(
                    "the required MTProto tunnel has no imported endpoint; "
                    "run: mpp proxy import <file> (no direct connection is made)"
                )
        else:
            server, port, secret = endpoint
            try:
                from telethon.network import ConnectionTcpMTProxyRandomizedIntermediate

                connection = ConnectionTcpMTProxyRandomizedIntermediate
            except Exception as exc:  # pragma: no cover - depends on Telethon
                raise SessionNotConfigured(
                    f"this Telethon build has no MTProxy transport: {exc}"
                ) from exc
            proxy = ("mtproxy", server, int(port), secret)
    return proxy, connection


def _client(config: AppConfig, api_pair: tuple[int, str] | None = None):
    """Build a Telethon client bound to the local session file."""
    api_id, api_hash = api_pair or _require_config(config)
    try:
        from telethon import TelegramClient
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise SessionNotConfigured(
            "telethon is not installed; run: pip install telethon"
        ) from exc

    path = session_file(config)
    path.parent.mkdir(parents=True, exist_ok=True)

    proxy, connection = telethon_transport(config)
    if connection is not None:
        return TelegramClient(
            str(path), api_id, api_hash, proxy=proxy, connection=connection
        )
    return TelegramClient(str(path), api_id, api_hash, proxy=proxy)


async def _describe(client) -> dict[str, Any]:
    me = await client.get_me()
    return {
        "account_id": int(getattr(me, "id", 0) or 0),
        "name": " ".join(
            part for part in (getattr(me, "first_name", ""), getattr(me, "last_name", "")) if part
        ).strip(),
        "username": str(getattr(me, "username", "") or ""),
        "phone_masked": mask_phone(str(getattr(me, "phone", "") or "")),
    }


async def _login(config: AppConfig, phone: str) -> dict[str, Any]:
    client = _client(config)
    configured_phone = phone or config.telegram.user_phone
    log.info("personal account login started (session: %s)", session_file(config).name)
    try:
        await client.start(
            phone=lambda: (
                configured_phone or input("Telegram phone (+98...): ").strip()
            ),
            code_callback=lambda: input("Login code: ").strip(),
            password=lambda: getpass.getpass("Two-step password (blank if none): "),
        )
        if not await client.is_user_authorized():
            raise SessionNotConfigured("login did not complete; the session is not authorized")
        info = await _describe(client)
    finally:
        await client.disconnect()
    log.info("personal account session stored for account #%s", info["account_id"])
    return info


async def _status(config: AppConfig) -> SessionStatus:
    path = session_file(config)
    exists = path.exists()
    if not is_configured(config):
        return SessionStatus(
            configured=False,
            session_exists=exists,
            path=str(path),
            error="api_id/api_hash are not configured",
        )
    if not exists:
        return SessionStatus(
            configured=True,
            session_exists=False,
            path=str(path),
            authorized=False,
        )

    client = _client(config)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return SessionStatus(
                configured=True,
                session_exists=True,
                path=str(path),
                authorized=False,
                error="the stored session is no longer authorized by Telegram",
            )
        info = await _describe(client)
        return SessionStatus(
            configured=True,
            session_exists=True,
            path=str(path),
            authorized=True,
            **info,
        )
    except Exception as exc:  # noqa: BLE001 - an unreachable session is not a login
        return SessionStatus(
            configured=True,
            session_exists=True,
            path=str(path),
            authorized=None,
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        try:
            await client.disconnect()
        except Exception:
            log.debug("client disconnect failed during session check", exc_info=True)


async def _logout(config: AppConfig) -> bool:
    """Revoke the session on the server when possible, then delete it locally."""
    path = session_file(config)
    revoked = False
    client = None
    try:
        client = _client(config)
        await client.connect()
        if await client.is_user_authorized():
            await client.log_out()
            revoked = True
    except SessionNotConfigured:
        client = None
    except Exception as exc:  # noqa: BLE001 - local cleanup still happens
        log.warning("server-side logout failed (%s); removing the local session", type(exc).__name__)
    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                log.debug("client disconnect failed during logout", exc_info=True)

    removed = False
    for candidate in (path, Path(str(path) + "-journal")):
        try:
            if candidate.exists():
                candidate.unlink()
                removed = True
        except OSError as exc:
            log.warning("could not remove %s: %s", candidate.name, exc)
    return revoked or removed


def ensure_account_row(config: AppConfig, info: dict[str, Any]) -> int:
    """Store the logged-in personal account as ``kind='user'`` and return its id.

    Only the display name and username are written: the phone number, the login
    code and the api_hash never reach the database or the logs.
    """
    from ..database import Account, Database

    label = (
        str(info.get("name") or "").strip()
        or (f"@{info['username']}" if info.get("username") else "")
        or "personal account"
    )
    db = Database(config.db.url)
    db.init()
    try:
        with db.session() as session:
            account = (
                session.query(Account)
                .filter(Account.platform == "telegram", Account.kind == "user")
                .order_by(Account.id)
                .first()
            )
            if account is None:
                account = Account(
                    platform="telegram",
                    label=label,
                    kind="user",
                    status="active",
                    enabled=True,
                )
                session.add(account)
            else:
                account.label = label
                account.status = "active"
                account.enabled = True
            session.commit()
            return int(account.id)
    finally:
        db.dispose()


# --------------------------------------------------------------------- public


def login(config: AppConfig, phone: str = "") -> dict[str, Any]:
    """Interactive login; stores the session on disk. Raises SessionNotConfigured."""
    _require_config(config)
    return asyncio.run(_login(config, phone))


def build_client(config: AppConfig, api_pair: tuple[int, str] | None = None):
    """A Telethon client for a step-by-step (non-interactive) login flow."""
    if api_pair is None:
        _require_config(config)
    return _client(config, api_pair)



def status(config: AppConfig) -> SessionStatus:
    """Read-only session status (no login prompt)."""
    return asyncio.run(_status(config))


def logout(config: AppConfig) -> bool:
    """Secure logout: revoke on the server, then delete the local session file."""
    return asyncio.run(_logout(config))
