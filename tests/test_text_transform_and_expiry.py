from __future__ import annotations

from datetime import timedelta

from mpp.core.text_transform import apply_text_policy, normalize_policy
from mpp.database import Customer
from mpp.database.clock import utcnow


def test_source_links_are_replaced_only_when_enabled():
    text = "منبع: @oldsource و https://t.me/oldsource و t.me/oldsource"
    off = apply_text_policy(text, source_refs=["oldsource"], replacement="@mydest")
    assert off == text

    on = apply_text_policy(
        text,
        source_refs=["oldsource"],
        replacement="@mydest",
        policy={"rewrite_source_links": True},
    )
    assert "@oldsource" not in on and "t.me/oldsource" not in on
    assert on.count("@mydest") == 3


def test_phone_and_banned_words_are_removed_without_touching_prices():
    policy = normalize_policy({
        "strip_phone_numbers": True,
        "banned_words": ["تبلیغ"],
    })
    text = "قیمت 150000 تومان، تماس 09121234567، تبلیغ کانال"
    result = apply_text_policy(text, policy=policy)
    assert "09121234567" not in result
    assert "150000" in result
    assert "تبلیغ" not in result
    assert "***" in result


def _linked_customer(app, days: float = 2.5):
    customer = app.customers.create_customer("expiring", initial_credits=100)
    app.onboarding.set_telegram_user_id(int(customer["id"]), "98765")
    with app.db.session() as session:
        row = session.get(Customer, int(customer["id"]))
        row.subscription_expires_at = utcnow() + timedelta(days=days)
        session.commit()
    return customer


class _DummyBot:
    def __init__(self):
        self.sent: list[tuple] = []

    async def send(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))
        return 1


def test_expiry_reminder_is_dmed_once_per_day(app):
    _linked_customer(app)
    object.__setattr__(app.config, "mock_mode", False)
    app.admin_bot = _DummyBot()

    assert app.send_expiry_reminders()["sent"] == 1
    chat_id, text, markup = app.admin_bot.sent[-1]
    assert chat_id == "98765"
    assert "3 روز دیگر" in text
    assert markup["inline_keyboard"][0][0]["callback_data"] == "cust:plans"

    assert app.send_expiry_reminders()["sent"] == 0


def test_expiry_reminder_skips_mock_mode_and_far_expiry(app):
    _linked_customer(app, days=20)
    object.__setattr__(app.config, "mock_mode", False)
    app.admin_bot = _DummyBot()
    assert app.send_expiry_reminders()["sent"] == 0

    object.__setattr__(app.config, "mock_mode", True)
    assert app.send_expiry_reminders()["sent"] == 0
