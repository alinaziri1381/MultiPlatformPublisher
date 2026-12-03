from __future__ import annotations

from tests.test_payment_flow import (
    ADMIN,
    CUSTOMER,
    _bot,
    _callback,
    _flat,
    _message,
)

VLESS = (
    "vless://11111111-1111-1111-1111-111111111111@example.com:443"
    "?type=tcp&security=tls#TestProfile"
)


def _texts(sent):
    return [item[1] for item in sent]


# --------------------------------------------------------------- role guard


def test_non_admin_start_has_no_admin_button_or_message(app):
    bot = _bot(app)
    _message(bot, CUSTOMER, "/start")
    buttons = [button for item in bot.sent for button in _flat(item[2])]
    assert not any(
        (button.get("callback_data") or "").startswith("adm:")
        for button in buttons
    )
    assert not any("مدیریت" in button["text"] for button in buttons)


def test_non_admin_admin_callback_is_an_alert_and_changes_nothing(app):
    bot = _bot(app)
    before = len(bot.sent)
    _callback(bot, CUSTOMER, "adm:kill:on")
    assert bot.answers[-1] == "⛔ دسترسی غیرمجاز"
    assert bot.alerts[-1] is True
    assert len(bot.sent) == before
    assert app.state.is_global_stop() is False


# ------------------------------------------------------------ plan editing


def test_admin_edits_price_duration_and_daily_quota_separately(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:plan:basic")
    callbacks = [b.get("callback_data") for b in _flat(bot.edits[-1][1])]
    assert "adm:plan:price:basic" in callbacks
    assert "adm:plan:days:basic" in callbacks
    assert "adm:plan:quota:basic" in callbacks

    _callback(bot, ADMIN, "adm:plan:price:basic")
    _message(bot, ADMIN, "250000", message_id=81)
    assert app.plans.get("basic")["price_toman"] == 250_000

    _callback(bot, ADMIN, "adm:plan:days:basic")
    _message(bot, ADMIN, "45", message_id=82)
    assert app.plans.get("basic")["duration_days"] == 45

    _callback(bot, ADMIN, "adm:plan:quota:basic")
    _message(bot, ADMIN, "80", message_id=83)
    assert app.plans.get("basic")["daily_quota"] == 80


def test_invalid_plan_amount_is_refused(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:plan:price:basic")
    _message(bot, ADMIN, "abc", message_id=84)
    assert app.plans.get("basic")["price_toman"] == 4_000_000
    assert any("فقط عدد" in text for text in _texts(bot.sent))


# --------------------------------------------------------- subscriptions


def test_admin_extends_and_suspends_a_customer_from_the_bot(app):
    customer = app.customers.create_customer("manual-1", plan_code="basic")
    customer_id = int(customer["id"])
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, f"adm:cust:{customer_id}")
    callbacks = [b.get("callback_data") for b in _flat(bot.edits[-1][1])]
    assert f"adm:cust:ext:{customer_id}" in callbacks
    assert f"adm:cust:susp:{customer_id}" in callbacks

    _callback(bot, ADMIN, f"adm:cust:ext:{customer_id}")
    assert any(
        b.get("callback_data") == f"adm:cust:ext:{customer_id}:30"
        for b in _flat(bot.edits[-1][1])
    )
    _callback(bot, ADMIN, f"adm:cust:ext:{customer_id}:30")
    assert app.customers.get_customer(customer_id)["subscription_expires_at"] is not None

    _callback(bot, ADMIN, f"adm:cust:susp:{customer_id}")
    assert "مطمئن هستید" in bot.edits[-1][0]
    _callback(bot, ADMIN, f"adm:cust:susp:{customer_id}:yes")
    assert app.customers.get_customer(customer_id)["status"] == "suspended"


# ------------------------------------------------------------- channel


def test_admin_changes_the_mandatory_channel_with_verification(app, monkeypatch):
    from mpp.customers.onboarding import POLICY_KEY

    monkeypatch.setattr(
        app.onboarding, "_bot_account_exists", lambda account_id: True
    )
    monkeypatch.setattr(
        app.onboarding, "verify_channel_access",
        lambda account_id, chat_ref: {"ok": True, "status": "administrator"},
    )
    app.onboarding._setting_set(
        POLICY_KEY,
        {"enabled": True, "chat_ref": "@old", "verifier_account_id": 1},
    )
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:channel")
    assert any(
        b.get("callback_data") == "adm:ch:change" for b in _flat(bot.edits[-1][1])
    )
    _callback(bot, ADMIN, "adm:ch:change")
    _message(bot, ADMIN, "@newchannel", message_id=85)
    assert app.onboarding.policy()["chat_ref"] == "@newchannel"
    assert any("تنظیم شد" in text for text in _texts(bot.sent))


def test_channel_change_is_refused_when_the_verifier_is_not_admin(app, monkeypatch):
    from mpp.customers.onboarding import POLICY_KEY

    monkeypatch.setattr(app.onboarding, "_bot_account_exists", lambda account_id: True)
    monkeypatch.setattr(
        app.onboarding, "verify_channel_access",
        lambda account_id, chat_ref: {"ok": False, "error": "ربات ادمین نیست"},
    )
    app.onboarding._setting_set(
        POLICY_KEY,
        {"enabled": True, "chat_ref": "@old", "verifier_account_id": 1},
    )
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:ch:change")
    _message(bot, ADMIN, "@badchannel", message_id=86)
    assert app.onboarding.policy()["chat_ref"] == "@old"
    assert any("تغییر نکرد" in text for text in _texts(bot.sent))


# --------------------------------------------------------------- tunnel


def test_admin_imports_a_tunnel_config_from_chat_and_manages_it(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:tun:add")
    _message(bot, ADMIN, VLESS, message_id=87)
    profiles = app.tunnel_profiles.list_profiles()
    assert len(profiles) == 1
    assert profiles[0]["protocol"] == "vless"
    assert profiles[0]["server_host"] == "example.com"
    assert any("1 کانفیگ ثبت شد" in text for text in _texts(bot.sent))

    _callback(bot, ADMIN, f"adm:tun:p:{profiles[0]['id']}")
    callbacks = [b.get("callback_data") for b in _flat(bot.edits[-1][1])]
    profile_id = profiles[0]["id"]
    assert f"adm:tun:use:{profile_id}" in callbacks
    assert f"adm:tun:ping:{profile_id}" in callbacks
    assert f"adm:tun:del:{profile_id}" in callbacks

    _callback(bot, ADMIN, f"adm:tun:del:{profile_id}")
    assert app.tunnel_profiles.list_profiles() == []


def test_bad_tunnel_config_is_reported_and_not_saved(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:tun:add")
    _message(bot, ADMIN, "http://not-a-proxy", message_id=88)
    assert app.tunnel_profiles.list_profiles() == []
    assert any("خط نامعتبر" in text for text in _texts(bot.sent))


# -------------------------------------------------------- source channel


def test_paid_customer_registers_the_source_channel(app, monkeypatch):
    customer = app.customers.create_customer("src-1", plan_code="basic")
    app.onboarding.set_telegram_user_id(int(customer["id"]), str(CUSTOMER))
    monkeypatch.setattr(
        app.onboarding, "check_source_channel",
        lambda customer_id, chat_ref, **kwargs: {
            "ok": True,
            "title": "کانال من",
            "external_id": chat_ref,
            "chat_ref": chat_ref,
        },
    )
    bot = _bot(app)
    _callback(bot, CUSTOMER, "cust:source")
    assert "کانال مبدأ" in bot.edits[-1][0]
    _message(bot, CUSTOMER, "@mysource", message_id=89)
    assert any("کانال مبدأ ثبت و تأیید شد" in text for text in _texts(bot.sent))
