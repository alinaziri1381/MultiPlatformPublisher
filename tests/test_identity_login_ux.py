"""UX pass: phone-only login, glass numpad, /start identity gate and names."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from mpp.admin import AdminBot
from mpp.database.models import Account, Customer
from mpp.identity import customer_label, person_label

ADMIN = 1
CUSTOMER = 2


class SessionPasswordNeededError(Exception):
    """Same class name Telethon uses, so classification works without it."""


class FakeClient:
    def __init__(self, *, password: bool = False) -> None:
        self.password = password
        self.sign_ins: list[dict] = []
        self.disconnected = False

    async def connect(self) -> None:
        return None

    async def disconnect(self) -> None:
        self.disconnected = True

    async def send_code_request(self, phone: str):
        self.phone = phone
        return SimpleNamespace(phone_code_hash="hash-123")

    async def sign_in(self, **kwargs):
        if self.password and "code" in kwargs:
            raise SessionPasswordNeededError("password needed")
        self.sign_ins.append(kwargs)
        return SimpleNamespace(id=777)

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self):
        return SimpleNamespace(
            id=777, username="ali_tg", first_name="علی", last_name="رضایی",
            phone="+989120000001",
        )


def _credential(app) -> None:
    if app.api_credentials.default() is None:
        app.api_credentials.add("owner", 12345, "0123456789abcdef0123456789abcdef")


def _bot(app, monkeypatch) -> tuple[AdminBot, list]:
    _credential(app)
    bot = AdminBot("token", [ADMIN], app)
    sent: list[tuple] = []
    edits: list[tuple] = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        sent.append((text, reply_markup, parse_mode))
        return len(sent)

    async def fake_edit(chat_id, message_id, text, reply_markup=None, parse_mode=None):
        edits.append((text, reply_markup))
        return True

    async def fake_answer(callback_id, text, **kwargs):
        return None

    async def fake_delete(chat_id, message_id):
        return None

    bot.send = fake_send  # type: ignore[method-assign]
    bot.edit_message = fake_edit  # type: ignore[method-assign]
    bot._answer = fake_answer  # type: ignore[method-assign]
    bot.delete_message = fake_delete  # type: ignore[method-assign]
    bot.sent = sent
    bot.edits = edits
    return bot, sent


def _message(bot: AdminBot, user_id: int, text: str, extra: dict | None = None) -> None:
    message = {
        "message_id": 10,
        "chat": {"id": user_id},
        "from": {"id": user_id},
        "text": text,
    }
    if extra:
        message.update(extra)
    asyncio.run(bot.handle_update({"message": message}))


def _callback(bot: AdminBot, user_id: int, data: str) -> None:
    asyncio.run(
        bot.handle_update(
            {
                "callback_query": {
                    "id": "cb",
                    "from": {"id": user_id},
                    "data": data,
                    "message": {"message_id": 60, "chat": {"id": user_id}},
                }
            }
        )
    )


def _customer(app) -> Customer:
    with app.db.session() as session:
        return (
            session.query(Customer)
            .filter(Customer.telegram_user_id == str(CUSTOMER))
            .one()
        )


# ------------------------------------------------------------ 1. phone login


def test_step_login_uses_the_default_credential_and_finishes(app):
    _credential(app)
    manager = app.sessions
    account = manager.register("phone only", phone="+989120000001")
    assert account["credential_id"] is not None, "default API credential must be attached"

    client = FakeClient()
    manager.build_client = lambda _account_id: client  # type: ignore[method-assign]

    started = asyncio.run(manager.start_login(account["id"], "+989120000001"))
    assert started["status"] == "code_sent"
    assert started["phone_masked"] != "+989120000001"

    result = asyncio.run(manager.submit_code(account["id"], "1 2-3 4 5"))
    assert result["ok"] is True
    assert result["name"] == "علی رضایی"
    assert client.sign_ins[0]["code"] == "12345"
    with app.db.session() as session:
        row = session.get(Account, account["id"])
        assert row.session_status == "authorized"


def test_step_login_asks_for_two_step_password_only_when_needed(app):
    _credential(app)
    manager = app.sessions
    account = manager.register("2fa", phone="+989120000002")
    client = FakeClient(password=True)
    manager.build_client = lambda _account_id: client  # type: ignore[method-assign]

    asyncio.run(manager.start_login(account["id"], "+989120000002"))
    assert asyncio.run(manager.submit_code(account["id"], "12345")) == {
        "id": account["id"], "status": "password_needed",
    }
    result = asyncio.run(manager.submit_password(account["id"], "my-password"))
    assert result["ok"] is True
    assert client.sign_ins[-1]["password"] == "my-password"


# --------------------------------------------------------- 2. bot glass numpad


def test_bot_numpad_enters_a_five_digit_code(app, monkeypatch):
    bot, sent = _bot(app, monkeypatch)
    _credential(app)
    app.sessions.register("bot login", phone="+989120000003")

    async def fake_start(account_id, phone):
        return {"id": account_id, "status": "code_sent", "phone_masked": "+98•••3"}

    seen_codes: list[str] = []

    async def fake_submit(account_id, code):
        seen_codes.append(code)
        return {"id": account_id, "ok": True, "name": "علی رضایی", "username": "ali_tg"}

    app.sessions.start_login = fake_start  # type: ignore[method-assign]
    app.sessions.submit_code = fake_submit  # type: ignore[method-assign]

    _callback(bot, ADMIN, "adm:login:new")
    _message(bot, ADMIN, "+989120000003")

    keyboard = next(
        (
            markup["inline_keyboard"]
            for _text, markup, _mode in sent
            if markup and "inline_keyboard" in markup
                and any(
                    b.get("callback_data") == "adm:login:d:0"
                    for row in markup["inline_keyboard"] for b in row
                )
        ),
        None,
    )
    assert keyboard, [text for text, _m, _p in sent]
    callbacks = [button["callback_data"] for row in keyboard for button in row]
    assert "adm:login:d:0" in callbacks
    assert "adm:login:ok" in callbacks
    assert any("⌫" in button["text"] for row in keyboard for button in row)
    assert any("کد را در چت تایپ نکنید" in text for text, _m, _p in sent)

    for digit in "12345":
        _callback(bot, ADMIN, f"adm:login:d:{digit}")
    _callback(bot, ADMIN, "adm:login:ok")
    assert seen_codes == ["12345"]
    assert "ورود انجام شد" in bot.sent[-1][0]


def test_bot_accepts_a_spaced_or_dashed_code_without_treating_it_as_text(app):
    from mpp.admin.control_panel import ControlPanel

    _credential(app)
    manager = app.sessions
    account = manager.register("dashed", phone="+989120000004")
    captured: list[str] = []

    async def fake_submit(account_id, code):
        captured.append(code)
        return {"id": account_id, "ok": True, "name": "علی", "username": "ali"}

    manager.submit_code = fake_submit  # type: ignore[method-assign]
    drawing_bot = SimpleNamespace(app=app, delete_message=_noop, send=_noop)
    panel = ControlPanel(drawing_bot)
    panel._auth_flows[str(ADMIN)] = {
        "account_id": account["id"], "phone": "+989120000004",
        "code": "", "step": "code",
    }
    handled = asyncio.run(
        panel.handle_auth_text(ADMIN, ADMIN, "1-2-3-4-5", message_id=99)
    )
    assert handled is True
    assert captured == ["12345"]


async def _noop(*_args, **_kwargs):
    return None


# ------------------------------------------------------- 3. /start identity gate


def test_start_collects_name_and_contact_before_the_customer_panel(app, monkeypatch):
    bot, sent = _bot(app, monkeypatch)
    # /start opens the brand hub; the customer funnel is entered directly here.
    asyncio.run(bot.control_panel.start(CUSTOMER, CUSTOMER, user={"id": CUSTOMER}))
    # Welcome first (banner caption when the picture goes through), then the ask.
    assert any("خوش آمدید" in text for text, _markup, _mode in sent)
    assert "نام و نام خانوادگی واقعی خود را بنویسید" in sent[-1][0]
    assert _customer(app).phone_number is None

    _message(bot, CUSTOMER, "مریم احمدی")
    assert sent[-1][1]["keyboard"][0][0]["request_contact"] is True
    assert _customer(app).display_name == "مریم احمدی"

    _message(
        bot, CUSTOMER, "",
        extra={"contact": {"user_id": CUSTOMER, "phone_number": "+989120000009"}},
    )
    customer = _customer(app)
    assert customer.phone_number == "+989120000009"
    assert any("ثبت‌نام شما تکمیل شد" in text for text, _markup, _mode in sent)

    asyncio.run(bot.control_panel.start(CUSTOMER, CUSTOMER, user={"id": CUSTOMER}))
    assert "ثبت‌نام" not in sent[-1][0]


def test_start_rejects_someone_elses_contact_card(app, monkeypatch):
    bot, sent = _bot(app, monkeypatch)
    asyncio.run(bot.control_panel.start(CUSTOMER, CUSTOMER, user={"id": CUSTOMER}))
    _message(
        bot, CUSTOMER, "",
        extra={"contact": {"user_id": 999, "phone_number": "+989120000010"}},
    )
    assert "شمارهٔ تماس خودتان" in sent[-1][0]
    assert _customer(app).phone_number is None


# --------------------------------------------- 4. names instead of numeric ids


def test_person_and_customer_labels_prefer_the_real_name(app):
    customer = app.customers.create_customer("cust-name", display_name="سارا محمدی")
    app.customers.update_profile(
        int(customer["id"]), username="sara_tg", phone_number="+989120000011"
    )
    loaded = app.customers.get_customer(int(customer["id"]))
    assert customer_label(loaded) == "سارا محمدی (@sara_tg · +989120000011)"
    assert person_label("علی رضایی", username="ali", phone="+98912") == (
        "علی رضایی (@ali · +98912)"
    )
    assert person_label("", username="ali", phone="+98912") == "@ali (+98912)"
    assert person_label("", username="", phone="", fallback="مشتری") == "مشتری"


def test_audit_and_admin_lists_show_names_not_raw_ids(app, monkeypatch):
    bot, _sent = _bot(app, monkeypatch)
    customer = app.customers.create_customer("cust-audit", display_name="رضا کریمی")
    app.customers.set_display_name(int(customer["id"]), "رضا کریمی", actor="manager")
    rows = app.audit_rows(limit=20)
    assert any(row["target"] == "رضا کریمی" for row in rows)
    assert not any("#2" in str(row["target"]) for row in rows)

    _callback(bot, ADMIN, "adm:customers")
    text = bot.edits[-1][0]
    assert "رضا کریمی" in text
    assert "cust-audit" not in text


@pytest.mark.parametrize(
    "bad", ["کاربر 2", "", "@ali"]
)
def test_identity_gate_treats_placeholders_as_incomplete(bad):
    from mpp.admin.control_panel import ControlPanel

    assert ControlPanel._profile_complete(
        {"display_name": bad, "phone_number": "+98912"}
    ) is False
