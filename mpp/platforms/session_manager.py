"""Multi-session Telethon management.

One Telegram *user* account = one row in ``accounts`` (``kind='user'``) with:

* its own API pair chosen from ``api_credentials`` (encrypted hash), and
* its own isolated ``.session`` SQLite file under ``data/sessions/``,
* optionally its own tunnel profile (``accounts.tunnel_profile_id``).

Nothing here invents credentials: a missing pair, a missing tunnel listener or
a revoked login is a *reported state*, never a silent direct connection.

Telegram failures are classified once (``classify_failure``) and persisted on
the account (``session_status``/``last_error``/``flood_until``) plus the audit
log, so the panel and the CLI show exactly why a session cannot be used.

Session-file safety: every account owns a distinct path, only one client per
account may be open in a process (``SessionBusy`` otherwise), and every client
is disconnected in a ``finally`` block or by ``close_all()`` on shutdown.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..database.clock import utcnow
from ..database.models import Account, ApiCredential, TunnelProfile
from .telegram_session import _describe, mask_phone, telethon_transport

log = logging.getLogger(__name__)

STATUS_UNKNOWN = "unknown"
STATUS_AUTHORIZED = "authorized"
STATUS_UNAUTHORIZED = "unauthorized"
STATUS_FLOOD = "flood_wait"
STATUS_UNREGISTERED = "auth_key_unregistered"
STATUS_BANNED = "banned"
STATUS_DEACTIVATED = "deactivated"
STATUS_PASSWORD = "password_needed"
STATUS_CODE_INVALID = "code_invalid"
STATUS_LOCKED = "locked"
STATUS_ERROR = "error"

# States that can only be fixed by logging in again on the phone.
RELOGIN_STATES = frozenset({STATUS_UNREGISTERED, STATUS_BANNED, STATUS_DEACTIVATED,
                            STATUS_UNAUTHORIZED})

_FATAL = frozenset({STATUS_UNREGISTERED, STATUS_BANNED, STATUS_DEACTIVATED})


class SessionError(ValueError):
    """Owner-facing validation error (never contains a secret)."""


class SessionNotFound(SessionError):
    """No ``kind='user'`` account with this id."""


class SessionConfigurationError(SessionError):
    """The session cannot be built (missing API pair, tunnel, telethon)."""


class SessionBusy(RuntimeError):
    """Another client in this process already holds the account's session file."""


class SessionUnavailable(RuntimeError):
    """Telegram refused the session; ``status`` carries the classified reason."""

    def __init__(self, status: str, message: str, retry_after: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = int(retry_after or 0)


@dataclass(frozen=True)
class TelegramFailure:
    status: str
    retry_after: int = 0
    fatal: bool = False
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "retry_after": self.retry_after,
            "fatal": self.fatal,
            "message": self.message,
        }


def _class_names(exc: BaseException) -> list[str]:
    return [cls.__name__ for cls in type(exc).__mro__]


def _seconds(exc: BaseException) -> int:
    for attribute in ("seconds", "retry_after"):
        try:
            value = int(getattr(exc, attribute, 0) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0


def classify_failure(exc: BaseException) -> TelegramFailure:
    """Map a Telethon error to a health status (works without importing Telethon)."""
    names = set(_class_names(exc))
    message = f"{type(exc).__name__}: {exc}"
    if "FloodWaitError" in names:
        return TelegramFailure(STATUS_FLOOD, _seconds(exc), False, message)
    if names & {"AuthKeyUnregisteredError", "SessionRevokedError", "AuthKeyDuplicatedError"}:
        return TelegramFailure(STATUS_UNREGISTERED, 0, True, message)
    if "UserDeactivatedBanError" in names:
        return TelegramFailure(STATUS_BANNED, 0, True, message)
    if "UserDeactivatedError" in names:
        return TelegramFailure(STATUS_DEACTIVATED, 0, True, message)
    if "SessionPasswordNeededError" in names:
        return TelegramFailure(STATUS_PASSWORD, 0, False, message)
    if names & {"PhoneCodeInvalidError", "PhoneCodeExpiredError", "PhoneNumberInvalidError"}:
        return TelegramFailure(STATUS_CODE_INVALID, 0, False, message)
    if "UnauthorizedError" in names or "AuthKeyError" in names:
        return TelegramFailure(STATUS_UNAUTHORIZED, 0, True, message)
    retry = _seconds(exc)
    return TelegramFailure(STATUS_FLOOD if retry else STATUS_ERROR, retry, False, message)


class SessionManager:
    """Owns every personal-account Telethon session of one process."""

    def __init__(
        self,
        config,
        db,
        api_credentials,
        state=None,
        *,
        client_factory: Callable[..., Any] | None = None,
        transport_resolver: Callable[[dict[str, Any] | None], tuple[Any, Any]] | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.api_credentials = api_credentials
        self.state = state
        self._client_factory = client_factory
        self._transport_resolver = transport_resolver
        self._open: dict[int, Any] = {}
        self._logins: dict[int, dict[str, Any]] = {}
        self._paths: dict[int, Path] = {}

    # ------------------------------------------------------------------ paths

    def session_path(self, account_id: int) -> Path:
        """Isolated session file: two accounts can never share one SQLite file."""
        folder = self.config.root / "data" / "sessions"
        return folder / f"account-{int(account_id)}.session"

    def session_files(self, account_id: int) -> tuple[Path, ...]:
        path = self.session_path(account_id)
        return (path, Path(str(path) + "-journal"))

    # ------------------------------------------------------------------ utils

    def _audit(self, action: str, account_id: Any,
               detail: dict[str, Any] | None = None, actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "telegram_session", account_id, detail or {})

    def _account(self, account_id: int) -> dict[str, Any]:
        with self.db.session() as session:
            account = session.get(Account, int(account_id))
            if account is None or account.platform != "telegram" or account.kind != "user":
                raise SessionNotFound(f"session #{account_id} not found")
            return {
                "id": int(account.id),
                "label": account.label or "",
                "enabled": bool(account.enabled),
                "status": account.session_status or STATUS_UNKNOWN,
                "api_credential_id": account.api_credential_id,
                "tunnel_profile_id": account.tunnel_profile_id,
                "phone_masked": account.phone_number or "",
                "last_error": account.last_error or "",
                "last_verified_at": account.last_verified_at,
                "flood_until": account.flood_until,
            }

    def _profile(self, profile_id: int | None) -> dict[str, Any] | None:
        if not profile_id:
            return None
        with self.db.session() as session:
            row = session.get(TunnelProfile, int(profile_id))
            if row is None:
                return None
            return {
                "id": int(row.id),
                "name": row.name,
                "protocol": row.protocol,
                "server_host": row.server_host,
                "server_port": row.server_port,
            }

    def _credential_pair(self, account: dict[str, Any]) -> tuple[int, str]:
        credential_id = account.get("api_credential_id")
        if credential_id:
            try:
                return self.api_credentials.secret(int(credential_id))
            except ValueError as exc:
                raise SessionConfigurationError(str(exc)) from exc
        # New sessions pick the default credential in ``register``; a row that
        # lost its credential must fail closed instead of silently borrowing
        # a different API identity.
        tg = self.config.telegram
        if tg.api_id and tg.api_hash:
            return int(tg.api_id), str(tg.api_hash)
        raise SessionConfigurationError(
            f"session #{account['id']} has no API pair: attach one with "
            "`mpp sessions attach-credential <id> --credential-id <id>` or set the "
            "one-time app pair with `mpp credentials add --label app --api-id … "
            "--api-hash …`"
        )

    def _default_transport(self, profile: dict[str, Any] | None) -> tuple[Any, Any]:
        """Per-session proxy: explicit profile first, then the global setting."""
        if profile is None:
            return telethon_transport(self.config)
        protocol = str(profile.get("protocol") or "").lower()
        if protocol == "mtproto":
            from ..tunnel.store import mtproto_endpoint

            endpoint = mtproto_endpoint(self.config)
            if endpoint is None:
                raise SessionConfigurationError(
                    "the session's tunnel profile is MTProto but no imported tg://proxy "
                    "endpoint exists; run: mpp proxy import <file>"
                )
            server, port, secret = endpoint
            try:
                from telethon.network import ConnectionTcpMTProxyRandomizedIntermediate
            except Exception as exc:  # pragma: no cover - depends on Telethon
                raise SessionConfigurationError(
                    f"this Telethon build has no MTProxy transport: {exc}"
                ) from exc
            return ("mtproxy", server, int(port), secret), ConnectionTcpMTProxyRandomizedIntermediate
        if protocol in {"vless", "vmess", "trojan", "ss", "xray-json", "sing-box-json"}:
            from .proxy import listener_ready

            proxy = self.config.proxy
            if not listener_ready(proxy.host, int(proxy.socks_port), timeout=1.0):
                raise SessionConfigurationError(
                    f"tunnel profile '{profile['name']}' needs the local listener "
                    f"{proxy.host}:{proxy.socks_port}; run: mpp tunnels connect"
                )
            return f"socks5://{proxy.host}:{int(proxy.socks_port)}", None
        raise SessionConfigurationError(
            f"unsupported tunnel protocol '{protocol or '?'}' for this session"
        )

    def _transport(self, profile: dict[str, Any] | None) -> tuple[Any, Any]:
        if self._transport_resolver is not None:
            return self._transport_resolver(profile)
        return self._default_transport(profile)

    # ------------------------------------------------------------------ reads

    def _row(self, account: Account, credential: ApiCredential | None,
             profile: TunnelProfile | None) -> dict[str, Any]:
        account_id = int(account.id)
        path = self.session_path(account_id)
        status = account.session_status or STATUS_UNKNOWN
        return {
            "id": account_id,
            "label": account.label or "",
            "enabled": bool(account.enabled),
            "credential_id": account.api_credential_id,
            "credential": credential.label if credential is not None else "",
            "tunnel_profile_id": account.tunnel_profile_id,
            "tunnel": profile.name if profile is not None else "",
            "tunnel_protocol": profile.protocol if profile is not None else "",
            "session_file": str(path),
            "session_exists": path.exists(),
            "session_bytes": path.stat().st_size if path.exists() else 0,
            "status": status,
            "phone_masked": account.phone_number or "",
            "last_error": account.last_error or "",
            "last_verified_at": account.last_verified_at,
            "flood_until": account.flood_until,
            "needs_relogin": status in RELOGIN_STATES,
            "open_in_process": account_id in self._open,
        }

    def list_sessions(self) -> list[dict[str, Any]]:
        with self.db.session() as session:
            accounts = (
                session.query(Account)
                .filter(Account.platform == "telegram", Account.kind == "user")
                .order_by(Account.id)
                .all()
            )
            rows = []
            for account in accounts:
                credential = (
                    session.get(ApiCredential, int(account.api_credential_id))
                    if account.api_credential_id
                    else None
                )
                profile = (
                    session.get(TunnelProfile, int(account.tunnel_profile_id))
                    if account.tunnel_profile_id
                    else None
                )
                rows.append(self._row(account, credential, profile))
            return rows

    def get(self, account_id: int) -> dict[str, Any]:
        for row in self.list_sessions():
            if row["id"] == int(account_id):
                return row
        raise SessionNotFound(f"session #{account_id} not found")

    def health_report(self) -> list[dict[str, Any]]:
        return [
            {
                "id": row["id"],
                "label": row["label"],
                "status": row["status"],
                "enabled": row["enabled"],
                "needs_relogin": row["needs_relogin"],
                "flood_until": row["flood_until"],
                "last_error": row["last_error"],
                "last_verified_at": row["last_verified_at"],
            }
            for row in self.list_sessions()
        ]

    # ----------------------------------------------------------------- writes

    def register(self, label: str, *, credential_id: int | None = None,
                 tunnel_profile_id: int | None = None,
                 phone: str = "", actor: str = "manager") -> dict[str, Any]:
        label = (label or "").strip()
        if not label:
            raise SessionError("session label cannot be empty")
        if credential_id is None:
            default = self.api_credentials.default()
            if default is None:
                raise SessionError(
                    "هیچ اعتبارنامهٔ API فعالی ثبت نشده است؛ مدیر باید یک‌بار آن را اضافه کند"
                )
            credential_id = int(default["id"])
        credential = self.api_credentials.get(int(credential_id))
        if credential is None:
            raise SessionError(f"API credential #{credential_id} not found")
        if not credential.get("enabled"):
            raise SessionError(f"API credential #{credential_id} is disabled")
        if tunnel_profile_id is not None and self._profile(int(tunnel_profile_id)) is None:
            raise SessionError(f"tunnel profile #{tunnel_profile_id} not found")
        with self.db.session() as session:
            account = Account(
                platform="telegram",
                label=label[:256],
                kind="user",
                status="active",
                enabled=True,
                api_credential_id=int(credential_id),
                tunnel_profile_id=int(tunnel_profile_id) if tunnel_profile_id else None,
                phone_number=mask_phone(phone) if phone else None,
                session_status=STATUS_UNKNOWN,
            )
            session.add(account)
            session.flush()
            account_id = int(account.id)
            session.commit()
        self._audit("session_registered", account_id,
                    {"label": label[:256], "credential_id": int(credential_id),
                     "tunnel_profile_id": int(tunnel_profile_id) if tunnel_profile_id else None},
                    actor=actor)
        return self.get(account_id)

    def attach_credential(self, account_id: int, credential_id: int, *,
                          actor: str = "manager") -> dict[str, Any]:
        self._account(account_id)
        credential = self.api_credentials.get(int(credential_id))
        if credential is None:
            raise SessionError(f"API credential #{credential_id} not found")
        with self.db.session() as session:
            account = session.get(Account, int(account_id))
            account.api_credential_id = int(credential_id)
            account.session_status = STATUS_UNKNOWN
            account.last_error = None
            session.commit()
        self._audit("session_credential_attached", account_id,
                    {"credential_id": int(credential_id)}, actor=actor)
        return self.get(account_id)

    def attach_tunnel(self, account_id: int, profile_id: int | None, *,
                      actor: str = "manager") -> dict[str, Any]:
        self._account(account_id)
        if profile_id is not None and self._profile(int(profile_id)) is None:
            raise SessionError(f"tunnel profile #{profile_id} not found")
        with self.db.session() as session:
            account = session.get(Account, int(account_id))
            account.tunnel_profile_id = int(profile_id) if profile_id else None
            session.commit()
        self._audit("session_tunnel_attached", account_id,
                    {"tunnel_profile_id": int(profile_id) if profile_id else None}, actor=actor)
        return self.get(account_id)

    def set_enabled(self, account_id: int, enabled: bool, *, actor: str = "manager") -> dict[str, Any]:
        self._account(account_id)
        with self.db.session() as session:
            account = session.get(Account, int(account_id))
            account.enabled = bool(enabled)
            account.status = "active" if enabled else "disabled"
            session.commit()
        self._audit("session_enabled" if enabled else "session_disabled", account_id, {}, actor=actor)
        return self.get(account_id)

    def mark_health(self, account_id: int, status: str, error: str = "", *,
                    retry_after: int = 0, actor: str = "system") -> dict[str, Any]:
        """Persist one classified health outcome (and audit it)."""
        status = (status or STATUS_ERROR)[:24]
        with self.db.session() as session:
            account = session.get(Account, int(account_id))
            if account is None:
                raise SessionNotFound(f"session #{account_id} not found")
            previous = account.session_status or STATUS_UNKNOWN
            account.session_status = status
            account.last_error = (error or None) if status != STATUS_AUTHORIZED else None
            if status == STATUS_AUTHORIZED:
                account.last_verified_at = utcnow()
                account.flood_until = None
                account.enabled = True
            if status == STATUS_FLOOD:
                seconds = max(1, int(retry_after or 0))
                account.flood_until = utcnow() + timedelta(seconds=seconds)
            if status in _FATAL:
                # A revoked/banned key can never send again: keep the row for
                # the health report but stop the scheduler from using it.
                account.enabled = False
            session.commit()
        self._audit("session_health", account_id,
                    {"previous": previous, "status": status,
                     "retry_after": int(retry_after or 0),
                     "error": (error or "")[:512]}, actor=actor)
        return {"id": int(account_id), "previous": previous, "status": status}

    # ----------------------------------------------------------------- clients

    def build_client(self, account_id: int):
        """Build (but do not connect) the account's Telethon client."""
        account = self._account(account_id)
        api_id, api_hash = self._credential_pair(account)
        profile = self._profile(account.get("tunnel_profile_id"))
        if account.get("tunnel_profile_id") and profile is None:
            raise SessionConfigurationError(
                f"session #{account_id} references tunnel profile "
                f"#{account['tunnel_profile_id']} which no longer exists"
            )
        proxy, connection = self._transport(profile)
        path = self.session_path(int(account_id))
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._client_factory is not None:
            return self._client_factory(
                path=path, api_id=api_id, api_hash=api_hash,
                proxy=proxy, connection=connection,
            )
        try:
            from telethon import TelegramClient
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise SessionConfigurationError(
                "telethon is not installed; run: pip install telethon"
            ) from exc
        if connection is not None:
            return TelegramClient(str(path), api_id, api_hash, proxy=proxy,
                                  connection=connection)
        return TelegramClient(str(path), api_id, api_hash, proxy=proxy)

    @asynccontextmanager
    async def open(self, account_id: int, *, actor: str = "system"):
        """Connect, verify authorization, yield the client, always disconnect."""
        account_id = int(account_id)
        account = self._account(account_id)
        if not account["enabled"] and account["status"] in _FATAL:
            raise SessionUnavailable(
                account["status"],
                f"session #{account_id} is {account['status']}; log in again",
            )
        if account_id in self._open:
            raise SessionBusy(f"session #{account_id} is already open in this process")
        client = self.build_client(account_id)
        self._open[account_id] = client
        try:
            await client.connect()
            authorized = bool(await client.is_user_authorized())
            if not authorized:
                self.mark_health(account_id, STATUS_UNAUTHORIZED,
                                 "the stored session is no longer authorized", actor=actor)
                raise SessionUnavailable(STATUS_UNAUTHORIZED,
                                         f"session #{account_id} is not authorized; run: "
                                         f"mpp sessions login {account_id}")
            info = await _describe(client)
            self.mark_health(account_id, STATUS_AUTHORIZED, actor=actor)
            self._audit("session_opened", account_id,
                        {"account_id": info["account_id"], "username": info["username"]},
                        actor=actor)
            yield client
        except SessionUnavailable:
            raise
        except Exception as exc:
            failure = classify_failure(exc)
            self.mark_health(account_id, failure.status, failure.message,
                             retry_after=failure.retry_after, actor=actor)
            raise SessionUnavailable(failure.status, failure.message,
                                     failure.retry_after) from exc
        finally:
            self._open.pop(account_id, None)
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001 - shutdown must never raise
                log.warning("session #%s did not disconnect cleanly", account_id)

    async def check(self, account_id: int) -> dict[str, Any]:
        """Live authorization check; returns a status dict instead of raising."""
        try:
            async with self.open(account_id, actor="cli") as client:
                info = await _describe(client)
        except SessionUnavailable as exc:
            return {"id": int(account_id), "ok": False, "status": exc.status,
                    "error": str(exc), "retry_after": exc.retry_after}
        except (SessionError, SessionBusy) as exc:
            return {"id": int(account_id), "ok": False, "status": STATUS_ERROR,
                    "error": str(exc), "retry_after": 0}
        return {"id": int(account_id), "ok": True, "status": STATUS_AUTHORIZED, **info}

    # ------------------------------------------------------- step-by-step login

    async def start_login(self, account_id: int, phone: str) -> dict[str, Any]:
        """Send a login code and keep the client open for the next step."""
        account_id = int(account_id)
        self._account(account_id)
        number = "".join(ch for ch in str(phone or "") if ch.isdigit() or ch == "+")
        if len(number.lstrip("+")) < 8:
            raise SessionError("شمارهٔ تلفن معتبر نیست")
        if account_id in self._open or account_id in self._logins:
            raise SessionBusy(f"session #{account_id} already has an active login")
        client = self.build_client(account_id)
        self._open[account_id] = client
        self._logins[account_id] = {"client": client, "phone": number, "hash": ""}
        try:
            await client.connect()
            sent = await client.send_code_request(number)
            self._logins[account_id]["hash"] = str(
                getattr(sent, "phone_code_hash", "") or ""
            )
        except Exception as exc:
            self._logins.pop(account_id, None)
            self._open.pop(account_id, None)
            try:
                await client.disconnect()
            except Exception:  # best effort cleanup
                log.debug("login cleanup disconnect failed", exc_info=True)
            failure = classify_failure(exc)
            self.mark_health(
                account_id, failure.status, failure.message,
                retry_after=failure.retry_after, actor="bot",
            )
            raise SessionUnavailable(
                failure.status, failure.message, failure.retry_after
            ) from exc
        self._audit("session_code_sent", account_id, {}, actor="bot")
        return {
            "id": account_id,
            "status": "code_sent",
            "phone_masked": mask_phone(number),
        }

    async def submit_code(self, account_id: int, code: str) -> dict[str, Any]:
        """Submit an OTP; return password_needed or the authorized account."""
        account_id = int(account_id)
        state = self._logins.get(account_id)
        if state is None:
            raise SessionError("درخواست ورود فعالی برای این سشن نیست؛ دوباره شروع کنید")
        digits = "".join(ch for ch in str(code or "") if ch.isdigit())
        if len(digits) < 4:
            raise SessionError("کد ورود باید ۵ رقم باشد")
        client = state["client"]
        try:
            await client.sign_in(
                phone=state["phone"], code=digits,
                phone_code_hash=state["hash"] or None,
            )
        except Exception as exc:
            if type(exc).__name__ == "SessionPasswordNeededError":
                return {"id": account_id, "status": "password_needed"}
            failure = classify_failure(exc)
            raise SessionUnavailable(
                failure.status, failure.message, failure.retry_after
            ) from exc
        return await self._finish_login(account_id)

    async def submit_password(self, account_id: int, password: str) -> dict[str, Any]:
        account_id = int(account_id)
        state = self._logins.get(account_id)
        if state is None:
            raise SessionError("درخواست ورود فعالی برای این سشن نیست؛ دوباره شروع کنید")
        if not str(password or ""):
            raise SessionError("رمز دو مرحله‌ای خالی است")
        try:
            await state["client"].sign_in(password=str(password))
        except Exception as exc:
            failure = classify_failure(exc)
            raise SessionUnavailable(
                failure.status, failure.message, failure.retry_after
            ) from exc
        return await self._finish_login(account_id)

    async def _finish_login(self, account_id: int) -> dict[str, Any]:
        state = self._logins.get(account_id)
        if state is None:
            raise SessionError("درخواست ورود فعالی برای این سشن نیست")
        client = state["client"]
        try:
            if not await client.is_user_authorized():
                raise SessionConfigurationError("ورود کامل نشد؛ سشن مجاز نیست")
            info = await _describe(client)
            self.mark_health(account_id, STATUS_AUTHORIZED, actor="bot")
            self._audit(
                "session_login", account_id,
                {"account_id": info["account_id"], "username": info["username"]},
                actor="bot",
            )
            return {"id": account_id, "ok": True, **info}
        finally:
            self._logins.pop(account_id, None)
            self._open.pop(account_id, None)
            try:
                await client.disconnect()
            except Exception:  # best effort cleanup
                log.debug("login finish disconnect failed", exc_info=True)

    async def cancel_login(self, account_id: int) -> bool:
        account_id = int(account_id)
        state = self._logins.pop(account_id, None)
        self._open.pop(account_id, None)
        if state is None:
            return False
        try:
            await state["client"].disconnect()
        except Exception:  # a dead socket is already closed
            log.debug("cancel_login disconnect failed", exc_info=True)
        return True

    async def login(self, account_id: int, phone: str = "", *,
                    code_callback: Callable[[], str] | None = None,
                    password_callback: Callable[[], str] | None = None,
                    phone_callback: Callable[[], str] | None = None) -> dict[str, Any]:
        """Interactive login for one registered session (never prints secrets)."""
        account_id = int(account_id)
        self._account(account_id)
        if account_id in self._open:
            raise SessionBusy(f"session #{account_id} is already open in this process")
        client = self.build_client(account_id)
        self._open[account_id] = client
        log.info("session #%s login started (%s)", account_id,
                 self.session_path(account_id).name)

        def _phone() -> str:
            if phone:
                return phone
            if phone_callback is not None:
                return phone_callback()
            return input("Telegram phone (+98...): ").strip()

        try:
            await client.start(
                phone=_phone,
                code_callback=code_callback or (lambda: input("Login code: ").strip()),
                password=password_callback or (
                    lambda: __import__("getpass").getpass("Two-step password (blank if none): ")),
            )
            if not await client.is_user_authorized():
                self.mark_health(account_id, STATUS_UNAUTHORIZED,
                                 "login did not complete", actor="cli")
                raise SessionConfigurationError("login did not complete; the session is not authorized")
            info = await _describe(client)
            self.mark_health(account_id, STATUS_AUTHORIZED, actor="cli")
            self._audit("session_login", account_id,
                        {"account_id": info["account_id"], "username": info["username"]},
                        actor="cli")
            return {"id": account_id, "ok": True, **info}
        except SessionConfigurationError:
            raise
        except Exception as exc:
            failure = classify_failure(exc)
            self.mark_health(account_id, failure.status, failure.message,
                             retry_after=failure.retry_after, actor="cli")
            raise SessionUnavailable(failure.status, failure.message,
                                     failure.retry_after) from exc
        finally:
            self._open.pop(account_id, None)
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                log.warning("session #%s did not disconnect cleanly after login", account_id)

    async def logout(self, account_id: int, *, revoke: bool = True) -> dict[str, Any]:
        """Revoke on the server when possible, then delete the local session file."""
        account_id = int(account_id)
        self._account(account_id)
        revoked = False
        try:
            client = self.build_client(account_id)
        except SessionConfigurationError as exc:
            client = None
            log.warning("logout for session #%s without a client: %s", account_id, exc)
        if client is not None:
            try:
                await client.connect()
                if revoke and await client.is_user_authorized():
                    await client.log_out()
                    revoked = True
            except Exception as exc:  # noqa: BLE001 - local cleanup still happens
                log.warning("server-side logout failed for session #%s (%s)",
                            account_id, type(exc).__name__)
            finally:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    log.warning("session #%s did not disconnect after logout", account_id)
        removed = []
        for path in self.session_files(account_id):
            try:
                if path.exists():
                    path.unlink()
                    removed.append(path.name)
            except OSError as exc:
                log.warning("could not remove %s: %s", path.name, exc)
        self.mark_health(account_id, STATUS_UNAUTHORIZED,
                         "the local session was removed by logout", actor="cli")
        self._audit("session_logout", account_id,
                    {"revoked": revoked, "removed": removed}, actor="cli")
        return {"id": account_id, "revoked": revoked, "removed": removed,
                "status": STATUS_UNAUTHORIZED}

    async def close_all(self) -> int:
        """Disconnect every client this manager opened (graceful shutdown)."""
        closed = 0
        for account_id, client in list(self._open.items()):
            try:
                await client.disconnect()
                closed += 1
            except Exception:  # noqa: BLE001
                log.warning("session #%s did not disconnect during shutdown", account_id)
            finally:
                self._open.pop(account_id, None)
        return closed

    def shutdown(self) -> int:
        """Synchronous cleanup for App.close(); safe when no loop is running."""
        if not self._open:
            return 0
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.close_all())
        log.warning("session shutdown requested from inside a running loop; "
                    "clients will be closed by their owners")
        return 0