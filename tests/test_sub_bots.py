"""The one-click sub-bot builder: config validation, keyboards, live routing."""

from __future__ import annotations

import json

import pytest

from mpp.sub_bots import (
    BRANDING_VERSION,
    DEFAULT_WELCOME,
    SUPPORT_URL,
    SubBotError,
    SubBotService,
    default_config,
    handle_update,
    inline_keyboard,
    load_config,
    plans_view,
    reply_keyboard,
    sync_default_branding,
    validate_config,
)


def test_default_config_is_a_complete_deep_copy():
    first = default_config()
    second = default_config()
    first["menus"].append({"id": "extra", "title": "x", "text": "x"})
    assert len(second["menus"]) == 2
    assert validate_config(second) == second


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda c: c["menus"].remove(next(m for m in c["menus"] if m["id"] == "main")), "main"),
        (lambda c: c["menus"].append(dict(c["menus"][0])), "تکراری"),
        (lambda c: c["buttons"].append(dict(c["buttons"][0])), "تکراری"),
        (lambda c: c["commands"].append({"command": "Bad Command", "description": "x"}), "معتبر نیست"),
        (
            lambda c: c["buttons"][0].update({"action": "menu", "target": "nowhere"}),
            "زیرمنو",
        ),
        (lambda c: c["buttons"][1].update({"action": "url", "target": "ftp://x"}), "http"),
        (lambda c: c["buttons"][1].update({"action": "text", "response": ""}), "پاسخ"),
        (lambda c: c.update({"welcome": ""}), "خوش‌آمدگویی"),
        (
            lambda c: c.update(
                {"menus": [{"id": f"m{i}", "title": "t", "text": "x"} for i in range(13)]}
            ),
            "۱۲",
        ),
    ],
)
def test_invalid_configs_are_rejected_with_a_persian_reason(mutate, message):
    config = default_config()
    mutate(config)
    with pytest.raises(SubBotError) as error:
        validate_config(config)
    assert message in str(error.value)


def test_configs_saved_before_the_switch_start_on_the_plain_menu():
    raw = default_config()
    raw.pop("ai_assistant")
    config, changed = load_config(json.dumps(raw, ensure_ascii=False))
    assert config["ai_assistant"] is False
    assert changed is True


def test_reply_and_inline_keyboards_carry_every_configured_button():
    config = validate_config(default_config())
    reply = reply_keyboard(config)
    labels = [cell["text"] for row in reply["keyboard"] for cell in row]
    assert reply["resize_keyboard"] is True
    assert "📊 پنل من" in labels and "🧭 راهنما" in labels
    # Two buttons per row, and no inline button leaks into the reply keyboard.
    assert all(len(row) <= 2 for row in reply["keyboard"])

    inline = inline_keyboard(config, "main")
    for row in inline["inline_keyboard"]:
        cell = row[0]
        # URL cells open Telegram's link chooser; every other one is a callback.
        assert "url" in cell or cell["callback_data"].startswith("sb:")
    inline_guide = inline_keyboard(config, "guide")
    assert inline_guide["inline_keyboard"][0][0]["callback_data"] == "sb:inline-home"
    config["buttons"] = [b for b in config["buttons"] if b["keyboard"] != "inline"]
    assert inline_keyboard(config, "main") is None


def test_url_buttons_become_url_cells_not_callbacks():
    config = default_config()
    config["buttons"].append(
        {
            "id": "inline-site",
            "label": "🌐 سایت",
            "keyboard": "inline",
            "menu": "main",
            "action": "url",
            "target": "https://example.com",
            "response": "",
        }
    )
    config = validate_config(config)
    cells = [
        row[0]
        for row in inline_keyboard(config, "main")["inline_keyboard"]
        if row[0]["text"] == "🌐 سایت"
    ]
    assert cells[0]["url"] == "https://example.com"
    assert "callback_data" not in cells[0]


class Recorder:
    """Records Bot API calls instead of touching Telegram."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, method: str, fields: dict | None = None) -> dict:
        self.calls.append((method, dict(fields or {})))
        return {"ok": True, "result": []}

    def methods(self) -> list[str]:
        return [method for method, _fields in self.calls]

    def texts(self) -> list[str]:
        return [
            fields.get("text", "")
            for method, fields in self.calls
            if method == "sendMessage"
        ]


def test_the_official_welcome_and_menu_are_the_advertised_identity():
    config = default_config()
    assert config["welcome"] == DEFAULT_WELCOME
    assert config["welcome"].startswith("💎 <b>به سامانه فورواردر خوش آمدید</b>")
    assert "علی نظیری" in config["welcome"]
    assert SUPPORT_URL in config["welcome"]
    # The channel link ships inside the welcome, not only in a button.
    assert "https://t.me/atuoforw" in config["welcome"]
    assert len(config["welcome"]) <= 1024  # it rides as a photo caption
    assert config["welcome"].rstrip().endswith(
        "یکی از گزینه‌های زیر را انتخاب کنید:"
    )
    labels = [b["label"] for b in config["buttons"] if b["keyboard"] == "inline"]
    assert labels[:4] == [
        "💎 مشاهده تعرفه‌ها و خرید اشتراک",
        "📖 راهنما و نحوه استفاده",
        "💬 ارتباط مستقیم با علی نظیری",
        "⚙️ وضعیت حساب و ربات‌های من",
    ]
    contact = next(b for b in config["buttons"] if b["id"] == "contact")
    assert contact["action"] == "url" and contact["target"] == SUPPORT_URL


def test_start_sends_the_welcome_menu_with_both_keyboards():
    config = validate_config(default_config())
    call = Recorder()
    handle_update(config, {"update_id": 1, "message": {"chat": {"id": 7}, "text": "/start"}}, call)
    assert call.methods() == ["sendMessage", "sendMessage"]
    first, second = call.calls
    assert "خوش آمدید" in first[1]["text"]
    assert first[1]["reply_markup"]["inline_keyboard"]
    assert second[1]["reply_markup"]["keyboard"]


def test_inline_callback_answers_and_runs_the_configured_response():
    config = validate_config(default_config())
    call = Recorder()
    handle_update(
        config,
        {
            "update_id": 2,
            "callback_query": {
                "id": "cb1",
                "data": "sb:status",
                "from": {"id": 7, "first_name": "کاربر"},
                "message": {"chat": {"id": 7}},
            },
        },
        call,
    )
    assert call.methods() == ["answerCallbackQuery", "sendMessage"]
    assert "وضعیت حساب" in call.texts()[0]
    assert "فعال" in call.texts()[0]


def test_menu_callback_renders_the_target_menu():
    config = validate_config(default_config())
    call = Recorder()
    handle_update(
        config,
        {
            "update_id": 3,
            "callback_query": {
                "id": "cb2",
                "data": "sb:guide",
                "message": {"chat": {"id": 7}},
            },
        },
        call,
    )
    _method, fields = call.calls[-1]
    assert "راهنما" in fields["text"]
    assert fields["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "sb:inline-home"


def test_reply_keyboard_label_and_unknown_text_are_handled():
    config = validate_config(default_config())
    call = Recorder()
    handle_update(
        config,
        {"update_id": 4, "message": {"chat": {"id": 7}, "text": "🧭 راهنما"}},
        call,
    )
    assert "راهنما" in call.texts()[0]

    call = Recorder()
    handle_update(
        config,
        {"update_id": 5, "message": {"chat": {"id": 7}, "text": "سلام"}},
        call,
    )
    assert "متوجه نشدم" in call.texts()[0]


def test_standalone_commands_answer(app):
    config = validate_config(default_config())
    for command, expected in (("/help", "راهنما"), ("/status", "فعال"), ("/plans", "تعرفه")):
        call = Recorder()
        handle_update(
            config,
            {"update_id": 6, "message": {"chat": {"id": 7}, "text": command}},
            call,
        )
        assert expected in call.texts()[0], command


def test_service_creates_publishes_and_persists_the_menu(app, monkeypatch):
    app.bots.verifier = lambda _token: {"ok": True, "username": "demo_bot", "id": "42"}
    calls: list[tuple[int, str, dict]] = []

    def transport_factory(account_id: int):
        def call(method: str, fields: dict | None = None) -> dict:
            calls.append((account_id, method, dict(fields or {})))
            return {"ok": True, "result": []}

        return call

    service = SubBotService(app, transport=transport_factory)
    started: list[int] = []
    monkeypatch.setattr(service, "start", lambda account_id: started.append(account_id) or True)

    created = service.create("دمو", "42:token-secret")
    assert created["username"] == "demo_bot"
    assert created["ok"] is True
    assert started == [created["account_id"]]
    methods = [method for _account, method, _fields in calls]
    assert "setMyCommands" in methods and "deleteWebhook" in methods
    commands = next(
        fields for _account, method, fields in calls if method == "setMyCommands"
    )["commands"]
    assert [item["command"] for item in commands][:2] == ["start", "plans"]

    rows = service.list_bots()
    assert len(rows) == 1
    row = rows[0]
    assert row["username"] == "demo_bot"
    assert row["menu_count"] == 2 and row["button_count"] == 8
    assert row["config"]["welcome"] == DEFAULT_WELCOME
    assert row["enabled"] is True
    assert row["ai_enabled"] is False

    assert service.set_ai_enabled(created["account_id"], True)["ai_enabled"] is True
    assert service.list_bots()[0]["ai_enabled"] is True
    # The web editor's payload has no switch key: a save keeps the stored value.
    without_switch = dict(service.list_bots()[0]["config"])
    without_switch.pop("ai_assistant")
    service.save(created["account_id"], without_switch)
    assert service.list_bots()[0]["ai_enabled"] is True

    config = dict(row["config"])
    config["welcome"] = "سلام تازه"
    config["buttons"].append(
        {
            "id": "inline-extra",
            "label": "➕ گزینهٔ تازه",
            "keyboard": "inline",
            "menu": "main",
            "action": "text",
            "target": "",
            "response": "پاسخ تازه",
        }
    )
    saved = service.save(created["account_id"], config)
    assert saved["config"]["welcome"] == "سلام تازه"
    assert service.list_bots()[0]["button_count"] == 9

    with app.db.session() as session:
        from mpp.database import SubBotConfig

        stored = json.loads(session.query(SubBotConfig).one().config_json)
    assert stored["welcome"] == "سلام تازه"
    assert "token-secret" not in json.dumps(stored, ensure_ascii=False)

    assert service.set_enabled(created["account_id"], False)["enabled"] is False
    assert service.remove(created["account_id"]) is True
    assert service.list_bots() == []


def test_service_refuses_a_token_telegram_does_not_confirm(app):
    app.bots.verifier = lambda _token: {"ok": False, "error": "401 Unauthorized"}
    service = SubBotService(app, transport=lambda _account: (lambda _m, _f=None: {}))
    with pytest.raises(SubBotError) as error:
        service.create("بد", "1:bad-token")
    assert "تأیید نشد" in str(error.value)
    assert service.list_bots() == []


def _legacy_config() -> dict:
    """A config saved by the previous shipped template."""
    return {
        "welcome": "👋 سلام! به ربات اختصاصی ما خوش آمدی.",
        "commands": [{"command": "start", "description": "شروع"}],
        "menus": [
            {"id": "main", "title": "منوی اصلی", "text": "انتخاب کن:"},
            {"id": "help", "title": "راهنما", "text": "برای شروع /start را بزن."},
        ],
        "buttons": [
            {
                "id": "reply-panel", "label": "📊 پنل من", "keyboard": "reply",
                "menu": "main", "action": "menu", "target": "main", "response": "",
            },
            {
                "id": "inline-status", "label": "📡 وضعیت سرویس", "keyboard": "inline",
                "menu": "main", "action": "text", "target": "", "response": "فعال",
            },
            {
                "id": "inline-custom", "label": "🎁 کد تخفیف", "keyboard": "inline",
                "menu": "main", "action": "text", "target": "", "response": "OFF",
            },
        ],
    }


def test_a_stored_bot_is_upgraded_to_the_official_template():
    config = _legacy_config()
    assert sync_default_branding(config) is True
    assert config["welcome"] == DEFAULT_WELCOME
    assert config["branding_version"] == BRANDING_VERSION
    assert [m["id"] for m in config["menus"]] == ["main", "guide"]
    ids = [b["id"] for b in config["buttons"]]
    assert "inline-status" not in ids and "reply-status" not in ids
    assert {"plans", "guide", "contact", "status"} <= set(ids)
    # The owner's own button survives, after the official ones.
    assert ids[-2:] == ["help-us", "inline-custom"]
    # The marker makes the migration run exactly once.
    assert sync_default_branding(config) is False


def test_an_owner_edited_welcome_is_never_rewritten_after_the_upgrade():
    config = default_config()
    config["welcome"] = "سلام، متن دلخواه من"
    assert sync_default_branding(config) is False
    assert config["welcome"] == "سلام، متن دلخواه من"


def test_plans_and_status_views_answer_from_the_live_data(app):
    text, markup = plans_view(app)
    assert "تعرفه" in text
    assert any("تومان" in line for line in text.splitlines())
    buy = [row[0] for row in markup["inline_keyboard"] if row and row[0].get("callback_data", "").startswith("sb:buy:")]
    assert buy, text
    urls = [cell.get("url") for row in markup["inline_keyboard"] for cell in row if cell.get("url")]
    assert SUPPORT_URL in urls

    # An id nobody registered gets the honest "not enrolled yet" answer.
    call = Recorder()
    handle_update(
        validate_config(default_config()),
        {
            "update_id": 9,
            "callback_query": {
                "id": "cb9",
                "data": "sb:status",
                "from": {"id": 123456, "first_name": "ناشناس"},
                "message": {"chat": {"id": 7}},
            },
        },
        call,
        app=app,
    )
    assert "ثبت نشده" in call.texts()[0]
    assert SUPPORT_URL in call.texts()[0]


def test_sync_branding_upgrades_stored_bots_just_once(app, monkeypatch):
    app.bots.verifier = lambda _token: {"ok": True, "username": "legacy_bot", "id": "77"}
    service = SubBotService(
        app, transport=lambda _account: (lambda _m, _f=None: {"ok": True, "result": []})
    )
    monkeypatch.setattr(service, "start", lambda account_id: True)
    created = service.create("قدیمی", "77:token")

    with app.db.session() as session:
        from mpp.database import SubBotConfig

        row = session.query(SubBotConfig).one()
        row.config_json = json.dumps(_legacy_config(), ensure_ascii=False)
        session.commit()

    result = service.sync_branding(publish=False)
    assert result["ok"] is True
    assert result["upgraded"] == [created["account_id"]]

    upgraded = service.list_bots()[0]["config"]
    assert upgraded["welcome"] == DEFAULT_WELCOME
    assert any(b["id"] == "inline-custom" for b in upgraded["buttons"])
    # Running it again changes nothing: the bots are already on this version.
    assert service.sync_branding(publish=False)["upgraded"] == []


def test_start_sends_the_banner_as_the_welcome_caption(app):
    """When the shipped banner exists, /start is one photo, not a text wall."""
    banner = app.config.data_dir / "branding" / "welcome-banner.jpg"
    banner.parent.mkdir(parents=True, exist_ok=True)
    banner.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

    calls: list[tuple[str, dict, list | None]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {}), files))
        return {"ok": True, "result": []}

    handle_update(
        validate_config(default_config()),
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42, "first_name": "A"},
                     "text": "/start"}},
        call,
        app=app,
    )
    photo = next(fields for method, fields, _files in calls if method == "sendPhoto")
    assert photo["parse_mode"] == "HTML"
    assert photo["caption"].startswith("💎 <b>به سامانه فورواردر")
    uploaded = next(files for method, _fields, files in calls if method == "sendPhoto")
    assert uploaded and uploaded[0][0] == "photo"
    welcome_texts = [
        fields["text"] for method, fields, _files in calls
        if method == "sendMessage" and "خوش آمدید" in fields.get("text", "")
    ]
    assert welcome_texts == []
