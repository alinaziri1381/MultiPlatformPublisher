"""Daily caps for the AI assistant: per user, per chat, per token budget.

The cap must be enforced *before* the API call (so repeated messages cannot
burn credit), counters must roll over daily, and every attempt must leave a
trace in the audit log and in the metrics store.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

import pytest

from mpp.ai.assistant import AiAssistantSettings, AiSettingsError, AssistantReply
from mpp.ai.quota import (
    DEFAULT_CHAT_DAILY_REQUESTS,
    DEFAULT_USER_DAILY_REQUESTS,
    DEFAULT_USER_DAILY_TOKENS,
    USAGE_KEY,
    AiUsageQuota,
)

ADMIN = 1
CUSTOMER = 2
OTHER = 3
CHAT = 500


# ------------------------------------------------------------------- defaults


def test_defaults_are_bounded_and_visible_in_the_panel(app):
    limits = app.ai_assistant.public()["limits"]
    assert limits == {
        "user": DEFAULT_USER_DAILY_REQUESTS,
        "chat": DEFAULT_CHAT_DAILY_REQUESTS,
        "tokens": DEFAULT_USER_DAILY_TOKENS,
    }
    verdict = app.ai_quota.check(CUSTOMER, CHAT)
    assert verdict.allowed is True
    assert verdict.user_requests == 0


def test_zero_means_unlimited(app):
    app.ai_assistant.set_daily_limit("user", "0")
    for _ in range(DEFAULT_USER_DAILY_REQUESTS + 3):
        app.ai_quota.record(CUSTOMER, CHAT)
    assert app.ai_quota.check(CUSTOMER, CHAT).allowed is True
    assert app.ai_assistant.public()["limits"]["user"] == 0


def test_invalid_limits_are_rejected_but_persian_digits_are_not(app):
    with pytest.raises(AiSettingsError):
        app.ai_assistant.set_daily_limit("user", "abc")
    with pytest.raises(AiSettingsError):
        app.ai_assistant.set_daily_limit("user", "-5")
    with pytest.raises(AiSettingsError):
        app.ai_assistant.set_daily_limit("chat", "999999")
    assert app.ai_assistant.set_daily_limit("chat", "۱۲")["limits"]["chat"] == 12


# --------------------------------------------------------------------- limits


def test_per_user_cap_blocks_after_the_limit(app):
    app.ai_assistant.set_daily_limit("user", "2")
    quota = app.ai_quota
    assert quota.check(CUSTOMER, CHAT).allowed is True
    quota.record(CUSTOMER, CHAT, prompt_tokens=5, completion_tokens=7)
    quota.record(CUSTOMER, CHAT)
    verdict = quota.check(CUSTOMER, CHAT)
    assert verdict.allowed is False
    assert verdict.reason == "user_request"
    assert (verdict.limit, verdict.used) == (2, 2)
    # Another customer is unaffected.
    assert quota.check(OTHER, CHAT).allowed is True


def test_chat_cap_is_shared_by_everyone_in_the_chat(app):
    app.ai_assistant.set_daily_limit("user", "10")
    app.ai_assistant.set_daily_limit("chat", "2")
    quota = app.ai_quota
    quota.record(CUSTOMER, CHAT)
    quota.record(OTHER, CHAT)
    verdict = quota.check(OTHER, CHAT)
    assert verdict.allowed is False
    assert verdict.reason == "chat_request"
    assert verdict.chat_requests == 2
    # The same customer in a private chat still has their own allowance.
    assert quota.check(CUSTOMER, CUSTOMER).allowed is True


def test_token_cap_blocks_even_with_requests_left(app):
    app.ai_assistant.set_daily_limit("user", "10")
    app.ai_assistant.set_daily_limit("token", "100")
    quota = app.ai_quota
    quota.record(CUSTOMER, CHAT, prompt_tokens=80, completion_tokens=30)
    verdict = quota.check(CUSTOMER, CHAT)
    assert verdict.allowed is False
    assert verdict.reason == "user_tokens"
    assert verdict.used == 110
    assert quota.usage(CUSTOMER, CHAT)["user_tokens"] == 110


def test_counters_roll_over_at_the_next_day(app, config):
    moment = {"now": datetime(2026, 12, 1, 23, 59)}
    quota = AiUsageQuota(
        app.db, app.ai_assistant, clock=lambda: moment["now"]
    )
    app.ai_assistant.set_daily_limit("user", "1")
    quota.record(CUSTOMER, CHAT)
    assert quota.check(CUSTOMER, CHAT).allowed is False
    assert quota.snapshot()["date"] == "2026-12-01"

    moment["now"] = datetime(2026, 12, 2, 0, 1)
    assert quota.check(CUSTOMER, CHAT).allowed is True
    assert quota.snapshot() == {
        "date": "2026-12-02",
        "users": 0,
        "requests": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "tokens": 0,
        "blocked": 0,
    }


def test_usage_row_is_separate_from_the_settings_row(app):
    from mpp.database import Setting

    app.ai_assistant.set_model("gpt-4o-mini")  # the settings row exists
    app.ai_quota.record(CUSTOMER, CHAT, prompt_tokens=3, completion_tokens=4)
    with app.db.session() as session:
        usage = session.get(Setting, USAGE_KEY)
        settings = session.get(Setting, "ai_assistant.settings")
    assert json.loads(usage.value_json)["users"][str(CUSTOMER)]["requests"] == 1
    # Counters never land in the settings row and no key/token text is stored.
    assert str(CUSTOMER) not in (settings.value_json or "")


# ---------------------------------------------------------- bot customer flow


def _bot(app):
    from mpp.admin import AdminBot

    bot = AdminBot("token", [ADMIN], app)
    bot.sent = []
    bot.edits = []
    bot.typed = []
    bot.deleted = []
    bot.answers = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        bot.sent.append((text, reply_markup))
        return len(bot.sent)

    async def fake_edit(chat_id, message_id, text, reply_markup=None, parse_mode=None):
        bot.edits.append((text, reply_markup))
        return True

    async def fake_typing(chat_id):
        bot.typed.append(chat_id)

    async def fake_answer(callback_id, text, **kwargs):
        bot.answers.append(text)

    async def fake_delete(chat_id, message_id):
        bot.deleted.append(message_id)

    bot.send = fake_send  # type: ignore[method-assign]
    bot.edit_message = fake_edit  # type: ignore[method-assign]
    bot.send_typing = fake_typing  # type: ignore[method-assign]
    bot._answer = fake_answer  # type: ignore[method-assign]
    bot.delete_message = fake_delete  # type: ignore[method-assign]
    return bot


def _message(bot, user_id, text, message_id=50):
    asyncio.run(
        bot.handle_update(
            {
                "message": {
                    "message_id": message_id,
                    "chat": {"id": user_id},
                    "from": {"id": user_id},
                    "text": text,
                }
            }
        )
    )


def _callback(bot, user_id, data, message_id=60):
    asyncio.run(
        bot.handle_update(
            {
                "callback_query": {
                    "id": "cb1",
                    "from": {"id": user_id},
                    "data": data,
                    "message": {"message_id": message_id, "chat": {"id": user_id}},
                }
            }
        )
    )


def _flat(markup):
    return [button for row in (markup or {}).get("inline_keyboard", []) for button in row]


class SpyClient:
    def __init__(self, text="پاسخ", ok=True):
        self.calls = 0
        self.text = text
        self.ok = ok

    async def answer(self, question, history=()):
        self.calls += 1
        # A failed call reports no tokens, exactly like the real client.
        return AssistantReply(
            ok=self.ok, text=self.text if self.ok else "",
            model="gpt-4o-mini", latency_ms=12,
            prompt_tokens=11 if self.ok else 0,
            completion_tokens=6 if self.ok else 0,
            error_code="" if self.ok else "NETWORK_ERROR",
        )

    async def test_connection(self):
        return await self.answer("ping")


def _enable_ai(app, **limits):
    app.ai_assistant.set_api_key("sk-quota-test-0001")
    app.ai_assistant.set_enabled(True)
    for kind, value in limits.items():
        app.ai_assistant.set_daily_limit(kind, str(value))


def _audit_actions(app):
    from mpp.database import AuditLog

    with app.db.session() as session:
        rows = session.query(AuditLog).all()
    return [(row.action, json.loads(row.detail_json or "{}")) for row in rows]


def test_answered_question_records_tokens_in_audit_and_metrics(app):
    _enable_ai(app)
    fake = SpyClient()
    app.ai = fake  # type: ignore[assignment]
    bot = _bot(app)

    _message(bot, CUSTOMER, "تعرفه چیه؟")

    assert fake.calls == 1
    actions = dict(_audit_actions(app))
    detail = actions["ai_assistant_answered"]
    assert detail["prompt_tokens"] == 11
    assert detail["completion_tokens"] == 6
    assert detail["model"] == "gpt-4o-mini"
    assert detail["requests_today"] == 1
    assert detail["tokens_today"] == 17
    # No conversation text is stored in the audit detail.
    assert "تعرفه" not in json.dumps(detail, ensure_ascii=False)

    snapshot = app.metrics.snapshot(24)
    assert snapshot["ai_requests"] == 1
    assert snapshot["ai_prompt_tokens"] == 11
    assert snapshot["ai_completion_tokens"] == 6
    assert app.ai_quota.usage(CUSTOMER, CUSTOMER)["user_tokens"] == 17


def test_cap_stops_the_second_message_before_the_api_call(app):
    _enable_ai(app, user=1)
    fake = SpyClient()
    app.ai = fake  # type: ignore[assignment]
    bot = _bot(app)

    _message(bot, CUSTOMER, "سؤال اول", message_id=51)
    _message(bot, CUSTOMER, "سؤال دوم", message_id=52)

    assert fake.calls == 1, "the second message must never reach the model"
    text, markup = bot.sent[-1]
    assert "پر شده است" in text
    assert "سقف: 1" in text
    assert "https://t.me/Alinazirii" in [b.get("url") for b in _flat(markup)]

    actions = _audit_actions(app)
    blocked = [detail for action, detail in actions if action == "ai_assistant_quota_blocked"]
    assert blocked and blocked[0]["reason"] == "user_request"
    assert blocked[0]["limit"] == 1 and blocked[0]["used"] == 1
    assert app.metrics.snapshot(24)["ai_requests_blocked"] == 1
    assert app.ai_quota.usage(CUSTOMER, CUSTOMER)["user_blocked"] == 1


def test_failed_call_still_counts_and_is_marked_in_metrics(app):
    _enable_ai(app)
    app.ai = SpyClient(ok=False)  # type: ignore[assignment]
    bot = _bot(app)

    _message(bot, CUSTOMER, "سلام")

    assert app.ai_quota.usage(CUSTOMER, CUSTOMER)["user_requests"] == 1
    snapshot = app.metrics.snapshot(24)
    assert snapshot["ai_requests"] == 1
    assert snapshot["ai_requests_failed"] == 1
    assert "ai_prompt_tokens" not in snapshot


def test_owner_connection_test_is_counted_but_never_capped(app):
    _enable_ai(app, user=1)
    app.ai = SpyClient()  # type: ignore[assignment]
    bot = _bot(app)
    _callback(bot, ADMIN, "adm:ai:test")
    assert app.metrics.snapshot(24)["ai_requests"] == 1
    # The owner's own test does not consume a customer's allowance.
    assert app.ai_quota.check(CUSTOMER, CUSTOMER).allowed is True


# ------------------------------------------------------------------ panel ui


def test_admin_panel_shows_caps_and_today_spend(app):
    _enable_ai(app)
    app.ai_quota.record(CUSTOMER, CHAT, prompt_tokens=100, completion_tokens=50)
    bot = _bot(app)
    _callback(bot, ADMIN, "adm:ai")
    text, markup = bot.edits[-1]
    assert "سقف مصرف روزانه" in text
    assert "هر کاربر" in text and "هر چت" in text
    assert "مصرف امروز: 1 درخواست" in text
    actions = {button.get("callback_data") for button in _flat(markup)}
    assert {"adm:ai:limit:user", "adm:ai:limit:chat", "adm:ai:limit:token"} <= actions


def test_limit_fsm_saves_the_new_number(app):
    bot = _bot(app)
    _callback(bot, ADMIN, "adm:ai:limit:user")
    assert "سقف درخواست روزانهٔ هر کاربر" in bot.edits[-1][0]

    _message(bot, ADMIN, "7", message_id=88)
    assert app.ai_assistant.public()["limits"]["user"] == 7
    assert "ذخیره شد" in bot.sent[-1][0]


def test_limit_fsm_rejects_a_non_number(app):
    bot = _bot(app)
    _callback(bot, ADMIN, "adm:ai:limit:token")
    _message(bot, ADMIN, "خیلی زیاد", message_id=89)
    assert app.ai_assistant.public()["limits"]["tokens"] == DEFAULT_USER_DAILY_TOKENS
    assert "عدد" in bot.sent[-1][0]
