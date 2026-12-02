"""Sub-bot plain text: the same assistant flow as the manager customer panel.

A subscriber usually talks to its own bot, so the assistant must answer there
too — with the same caps, history window, failure text and human-support
button — while leaving commands, reply-keyboard labels and group chats alone.
"""

from __future__ import annotations

from mpp.ai.assistant import AssistantReply
from mpp.sub_bots import default_config, handle_update, validate_config

CUSTOMER = 7
SUPPORT_URL = "https://t.me/Alinazirii"


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, method, fields=None):
        self.calls.append((method, dict(fields or {})))
        return {"ok": True}

    def methods(self) -> list[str]:
        return [method for method, _fields in self.calls]

    def texts(self) -> list[str]:
        return [
            fields.get("text", "")
            for method, fields in self.calls
            if method == "sendMessage"
        ]

    def last_markup(self) -> dict:
        return self.calls[-1][1].get("reply_markup") or {}


class SpyClient:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.calls = 0
        self.seen: list[str] = []
        self.histories: list[list[dict]] = []

    async def answer(self, question, history=()):
        self.calls += 1
        self.seen.append(question)
        self.histories.append(list(history))
        return AssistantReply(
            ok=self.ok,
            text="پلن نامحدود ماهانه ۴۹۹ هزار تومان است." if self.ok else "",
            model="gpt-4o-mini",
            latency_ms=20,
            prompt_tokens=12 if self.ok else 0,
            completion_tokens=9 if self.ok else 0,
            error_code="" if self.ok else "NETWORK_ERROR",
        )


def _config(*, ai: bool = True):
    config = default_config()
    config["ai_assistant"] = ai
    return validate_config(config)


def _plain(text: str, *, chat_id=CUSTOMER, chat_type="private", user_id=CUSTOMER):
    return {
        "update_id": 10,
        "message": {
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": user_id, "first_name": "مشتری"},
            "text": text,
        },
    }


def _enable_ai(app, **limits):
    app.ai_assistant.set_api_key("sk-subbot-test-01")
    app.ai_assistant.set_enabled(True)
    for kind, value in limits.items():
        app.ai_assistant.set_daily_limit(kind, str(value))


def _ask(app, text, *, account_id=3, config=None, **kwargs) -> Recorder:
    call = Recorder()
    handle_update(
        config or _config(), _plain(text, **kwargs), call,
        app=app, account_id=account_id,
    )
    return call


def _urls(call: Recorder) -> list[str]:
    markup = call.last_markup()
    return [
        button.get("url")
        for row in markup.get("inline_keyboard", [])
        for button in row
    ]


# ------------------------------------------------------------------ answering


def test_plain_text_is_answered_by_the_assistant_with_the_support_button(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    call = _ask(app, "تعرفه چیه؟")

    assert call.methods() == ["sendChatAction", "sendMessage"]
    assert call.calls[0][1]["action"] == "typing"
    text = call.texts()[-1]
    assert text.startswith("🤖 دستیار هوشمند:")
    assert "پلن نامحدود" in text
    assert SUPPORT_URL in _urls(call)
    assert spy.seen == ["تعرفه چیه؟"]


def test_a_bot_with_its_switch_off_falls_back_to_the_plain_menu(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    call = _ask(app, "تعرفه چیه؟", config=_config(ai=False))

    assert spy.calls == 0
    assert "sendChatAction" not in call.methods()
    assert "متوجه نشدم" in call.texts()[-1]


def test_disabled_assistant_keeps_the_old_unknown_text_menu(app):
    call = _ask(app, "سلام")
    assert "sendChatAction" not in call.methods()
    assert "متوجه نشدم" in call.texts()[-1]
    assert call.last_markup().get("inline_keyboard")


def test_group_chat_is_not_answered_line_by_line(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    call = _ask(app, "سلام", chat_type="group")

    assert spy.calls == 0
    assert "متوجه نشدم" in call.texts()[-1]


def test_reply_keyboard_label_wins_over_the_assistant(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    call = _ask(app, "🧭 راهنما")

    assert spy.calls == 0
    assert "راهنما" in call.texts()[-1]


def test_commands_are_untouched(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]
    call = Recorder()
    handle_update(
        _config(), _plain("/start"), call, app=app, account_id=3,
    )
    assert spy.calls == 0
    assert "خوش آمدید" in call.texts()[0]


# --------------------------------------------------------------------- limits


def test_daily_cap_stops_the_second_message_before_the_api_call(app):
    _enable_ai(app, user=1)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    _ask(app, "سؤال اول")
    blocked = _ask(app, "سؤال دوم")

    assert spy.calls == 1
    assert "پر شده است" in blocked.texts()[-1]
    assert "سقف: 1" in blocked.texts()[-1]
    assert SUPPORT_URL in _urls(blocked)
    assert app.metrics.snapshot(24)["ai_requests_blocked"] == 1


def test_failure_falls_back_to_human_support(app):
    _enable_ai(app)
    app.ai = SpyClient(ok=False)  # type: ignore[assignment]

    call = _ask(app, "سلام")

    assert "نتوانستم" in call.texts()[-1]
    assert SUPPORT_URL in _urls(call)


# -------------------------------------------------------------------- memory


def test_context_memory_keeps_three_messages_per_user_and_bot(app):
    _enable_ai(app)
    spy = SpyClient()
    app.ai = spy  # type: ignore[assignment]

    _ask(app, "سؤال ۱", account_id=3)
    _ask(app, "سؤال ۲", account_id=3)

    assert spy.histories[0] == []
    assert len(spy.histories[1]) == 2
    assert spy.histories[1][0] == {"role": "user", "content": "سؤال ۱"}

    # Another sub-bot has its own window for the same customer.
    _ask(app, "سؤال ۳", account_id=4)
    assert spy.histories[2] == []

    for index in range(4, 8):
        _ask(app, f"سؤال {index}", account_id=3)
    assert len(spy.histories[-1]) == 3


def test_assistant_usage_is_counted_and_audited_once_for_the_sub_bot(app):
    import json

    from mpp.database import AuditLog

    _enable_ai(app)
    app.ai = SpyClient()  # type: ignore[assignment]

    _ask(app, "تعرفه چیه؟")

    usage = app.ai_quota.usage(CUSTOMER, CUSTOMER)
    assert usage["user_requests"] == 1
    assert usage["user_tokens"] == 21

    with app.db.session() as session:
        rows = session.query(AuditLog).all()
    answered = [row for row in rows if row.action == "ai_assistant_answered"]
    assert len(answered) == 1
    detail = json.loads(answered[0].detail_json)
    assert detail["prompt_tokens"] == 12 and detail["completion_tokens"] == 9
    assert "تعرفه" not in json.dumps(detail, ensure_ascii=False)
