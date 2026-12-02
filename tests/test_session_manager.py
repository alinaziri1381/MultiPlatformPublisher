"""Multi-session Telethon management: isolation, transport, health and cleanup."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from mpp.database import Account, AuditLog
from mpp.platforms.session_manager import (
    STATUS_AUTHORIZED,
    STATUS_BANNED,
    STATUS_FLOOD,
    STATUS_UNAUTHORIZED,
    STATUS_UNREGISTERED,
    SessionBusy,
    SessionConfigurationError,
    SessionError,
    SessionManager,
    classify_failure,
)

# --------------------------------------------------------------------- fakes


class FloodWaitError(Exception):
    def __init__(self, seconds: int) -> None:
        super().__init__(f"A wait of {seconds} seconds is required")
        self.seconds = seconds


class AuthKeyUnregisteredError(Exception):
    pass


class UserDeactivatedBanError(Exception):
    pass


class ConnectionLostError(Exception):
    pass


def _me() -> SimpleNamespace:
    return SimpleNamespace(
        id=777001, first_name="Test", last_name="Account",
        username="test_account", phone="+989121234567",
    )


class FakeClient:
    def __init__(self, *, authorized: bool = True, connect_error: Exception | None = None) -> None:
        self.authorized = authorized
        self.connect_error = connect_error
        self.connected = False
        self.disconnected = False
        self.logged_out = False
        self.started: dict = {}

    async def connect(self) -> None:
        if self.connect_error is not None:
            raise self.connect_error
        self.connected = True

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def get_me(self):
        return _me()

    async def disconnect(self) -> None:
        self.disconnected = True
        self.connected = False

    async def start(self, **kwargs) -> None:
        self.started = kwargs
        self.authorized = True
        self.connected = True

    async def log_out(self) -> None:
        self.logged_out = True
        self.authorized = False


def _manager(app, clients: list[FakeClient], *, client_kwargs: dict | None = None,
             seen_profiles: list | None = None) -> SessionManager:
    kwargs = client_kwargs or {}

    def factory(**_ignored):
        client = FakeClient(**kwargs)
        clients.append(client)
        return client

    def resolver(profile):
        if seen_profiles is not None:
            seen_profiles.append(profile)
        return None, None

    return SessionManager(
        app.config, app.db, app.api_credentials, app.state,
        client_factory=factory, transport_resolver=resolver,
    )


def _credential(app, label: str = "pair", api_id: int = 12345):
    return app.api_credentials.add(label, api_id, "a" * 32, actor="test")


def _register(app, manager: SessionManager, label: str = "session-a",
              credential_id: int | None = None, tunnel_profile_id: int | None = None):
    credential_id = credential_id or _credential(app, label=f"pair-{label}")["id"]
    return manager.register(label, credential_id=credential_id,
                            tunnel_profile_id=tunnel_profile_id, actor="test")


# ------------------------------------------------------------------ isolation


def test_each_session_gets_its_own_file_and_credential(app):
    manager = _manager(app, [])
    first = _register(app, manager, "alpha")
    second = _register(app, manager, "beta")

    assert first["id"] != second["id"]
    assert first["session_file"] != second["session_file"]
    assert first["session_file"].endswith(f"account-{first['id']}.session")
    assert first["credential_id"] != second["credential_id"]
    assert first["status"] == "unknown"
    assert first["session_exists"] is False

    rows = manager.list_sessions()
    assert {row["label"] for row in rows} == {"alpha", "beta"}
    assert all(row["session_exists"] is False for row in rows)


def test_register_refuses_an_unknown_or_disabled_credential(app):
    manager = _manager(app, [])
    with pytest.raises(SessionError):
        manager.register("x", credential_id=999, actor="test")

    row = _credential(app, label="disabled")
    app.api_credentials.update(row["id"], enabled=False, actor="test")
    with pytest.raises(SessionError):
        manager.register("y", credential_id=row["id"], actor="test")


def test_each_session_resolves_its_own_tunnel_profile(app):
    profile = app.tunnel_profiles.save(
        "tunnel-a", "vless://11111111-2222-3333-4444-555555555555@example.com:443"
        "?type=tcp&security=tls", actor="test",
    )
    seen: list = []
    manager = _manager(app, [], seen_profiles=seen)
    with_tunnel = _register(app, manager, "with-tunnel", tunnel_profile_id=profile["id"])
    without = _register(app, manager, "without-tunnel")

    assert with_tunnel["tunnel"] == "tunnel-a"
    assert with_tunnel["tunnel_protocol"] == "vless"
    assert without["tunnel"] == ""

    manager.build_client(with_tunnel["id"])
    manager.build_client(without["id"])
    assert seen[0] is not None and seen[0]["id"] == profile["id"]
    assert seen[1] is None


def test_attach_credential_and_clear_tunnel_are_audited(app):
    manager = _manager(app, [])
    session = _register(app, manager, "switchable")
    other = _credential(app, label="second", api_id=54321)

    updated = manager.attach_credential(session["id"], other["id"], actor="test")
    assert updated["credential_id"] == other["id"]
    assert updated["credential"] == "second"

    with app.db.session() as db:
        actions = {row.action for row in db.query(AuditLog).all()}
    assert "session_credential_attached" in actions


def test_a_missing_api_pair_fails_closed(app):
    manager = _manager(app, [])
    session = _register(app, manager, "no-pair")
    with app.db.session() as db:
        account = db.get(Account, session["id"])
        account.api_credential_id = None
        db.commit()

    with pytest.raises(SessionConfigurationError):
        manager.build_client(session["id"])


# --------------------------------------------------------------- error states


@pytest.mark.parametrize(
    "exc, status, retry, fatal",
    [
        (FloodWaitError(42), STATUS_FLOOD, 42, False),
        (AuthKeyUnregisteredError("revoked"), STATUS_UNREGISTERED, 0, True),
        (UserDeactivatedBanError("banned"), STATUS_BANNED, 0, True),
    ],
)
def test_classify_failure_maps_telegram_errors(exc, status, retry, fatal):
    failure = classify_failure(exc)
    assert failure.status == status
    assert failure.retry_after == retry
    assert failure.fatal is fatal
    assert type(exc).__name__ in failure.message


def test_flood_wait_is_persisted_with_a_deadline_and_audit(app):
    manager = _manager(app, [], client_kwargs={"connect_error": FloodWaitError(90)})
    session = _register(app, manager, "flooding")

    result = asyncio.run(manager.check(session["id"]))
    assert result["ok"] is False
    assert result["status"] == STATUS_FLOOD
    assert result["retry_after"] == 90

    row = manager.get(session["id"])
    assert row["status"] == STATUS_FLOOD
    assert row["flood_until"] is not None
    assert "FloodWaitError" in row["last_error"]
    assert row["enabled"] is True
    with app.db.session() as db:
        entry = db.query(AuditLog).filter(AuditLog.action == "session_health").first()
    assert entry is not None and entry.target_id == str(session["id"])


def test_revoked_auth_key_disables_the_session(app):
    clients: list[FakeClient] = []
    manager = _manager(app, clients, client_kwargs={"connect_error": AuthKeyUnregisteredError()})
    session = _register(app, manager, "revoked")

    result = asyncio.run(manager.check(session["id"]))
    assert result["status"] == STATUS_UNREGISTERED
    row = manager.get(session["id"])
    assert row["enabled"] is False
    assert row["needs_relogin"] is True

    # A disabled fatal session never tries to connect again.
    again = asyncio.run(manager.check(session["id"]))
    assert again["ok"] is False and again["status"] == STATUS_UNREGISTERED
    assert len(clients) == 1


def test_banned_account_is_recorded_as_banned(app):
    manager = _manager(app, [], client_kwargs={"connect_error": UserDeactivatedBanError("x")})
    session = _register(app, manager, "banned")
    asyncio.run(manager.check(session["id"]))
    row = manager.get(session["id"])
    assert row["status"] == STATUS_BANNED and row["enabled"] is False


def test_unauthorized_session_points_at_the_login_command(app):
    manager = _manager(app, [], client_kwargs={"authorized": False})
    session = _register(app, manager, "unauthorized")
    result = asyncio.run(manager.check(session["id"]))
    assert result["status"] == STATUS_UNAUTHORIZED
    assert "sessions login" in result["error"]
    assert manager.get(session["id"])["needs_relogin"] is True


def test_authorized_check_marks_health_ok(app):
    manager = _manager(app, [])
    session = _register(app, manager, "healthy")
    result = asyncio.run(manager.check(session["id"]))
    assert result["ok"] is True
    assert result["status"] == STATUS_AUTHORIZED
    assert result["username"] == "test_account"
    row = manager.get(session["id"])
    assert row["status"] == STATUS_AUTHORIZED
    assert row["last_verified_at"] is not None
    assert row["last_error"] == ""


def test_unexpected_error_is_stored_as_error(app):
    manager = _manager(app, [], client_kwargs={"connect_error": ConnectionLostError("offline")})
    session = _register(app, manager, "unstable")
    result = asyncio.run(manager.check(session["id"]))
    assert result["status"] == "error"
    assert "ConnectionLostError" in manager.get(session["id"])["last_error"]


# ------------------------------------------------------------- client lifecycle


def test_one_client_per_session_and_clean_disconnect(app):
    clients: list[FakeClient] = []
    manager = _manager(app, clients)
    session = _register(app, manager, "busy")

    async def scenario() -> bool:
        async with manager.open(session["id"]) as client:
            assert client.connected is True
            assert manager.get(session["id"])["open_in_process"] is True
            try:
                async with manager.open(session["id"]):
                    return False
            except SessionBusy:
                return True

    assert asyncio.run(scenario()) is True
    assert clients[0].disconnected is True
    assert manager.get(session["id"])["open_in_process"] is False

    # The file is free again, so a later check can open it.
    assert asyncio.run(manager.check(session["id"]))["ok"] is True
    assert len(clients) == 2


def test_connect_failure_still_disconnects(app):
    clients: list[FakeClient] = []
    manager = _manager(app, clients, client_kwargs={"connect_error": FloodWaitError(5)})
    session = _register(app, manager, "crashes")
    asyncio.run(manager.check(session["id"]))
    assert clients[0].disconnected is True
    assert manager._open == {}


def test_close_all_disconnects_every_open_session(app):
    manager = _manager(app, [])
    first = _register(app, manager, "one")
    second = _register(app, manager, "two")
    client_one, client_two = FakeClient(), FakeClient()
    manager._open = {first["id"]: client_one, second["id"]: client_two}

    closed = asyncio.run(manager.close_all())
    assert closed == 2
    assert client_one.disconnected and client_two.disconnected
    assert manager._open == {}
    assert manager.shutdown() == 0


def test_login_stores_the_session_and_reports_the_account(app):
    clients: list[FakeClient] = []
    manager = _manager(app, clients, client_kwargs={"authorized": False})
    session = _register(app, manager, "login")

    result = asyncio.run(manager.login(
        session["id"], phone="+989121234567",
        code_callback=lambda: "12345", password_callback=lambda: "",
    ))
    assert result["ok"] is True and result["username"] == "test_account"
    assert clients[0].started["phone"]() == "+989121234567"
    assert manager.get(session["id"])["status"] == STATUS_AUTHORIZED
    assert clients[0].disconnected is True


def test_logout_removes_the_isolated_session_file(app):
    manager = _manager(app, [])
    session = _register(app, manager, "logout")
    path = manager.session_path(session["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-session")

    result = asyncio.run(manager.logout(session["id"]))
    assert result["revoked"] is True
    assert path.name in result["removed"]
    assert path.exists() is False
    assert manager.get(session["id"])["status"] == STATUS_UNAUTHORIZED


def test_health_report_lists_needs_relogin(app):
    manager = _manager(app, [])
    session = _register(app, manager, "health")
    manager.mark_health(session["id"], STATUS_UNREGISTERED, "revoked", actor="test")
    report = manager.health_report()
    row = next(item for item in report if item["id"] == session["id"])
    assert row["needs_relogin"] is True
    assert row["enabled"] is False