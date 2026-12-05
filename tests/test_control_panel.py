from __future__ import annotations

import asyncio

from mpp.admin import AdminBot

ADMIN = 1
CUSTOMER = 2


def _bot(app, admin_ids=(ADMIN,)):
    bot = AdminBot("token", list(admin_ids), app)
    bot.sent = []
    bot.edits = []
    bot.answers = []
    bot.photos = []
    bot.captions = []
    bot.alerts = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        bot.sent.append((text, reply_markup))
        return len(bot.sent)

    async def fake_send_photo(chat_id, photo, caption="", reply_markup=None):
        bot.photos.append((chat_id, photo, caption, reply_markup))
        return len(bot.photos)

    async def fake_edit_caption(chat_id, message_id, caption, reply_markup=None):
        bot.captions.append((caption, reply_markup))
        return True

    def fake_save_file(file_id, directory, name="receipt"):
        return ""

    bot.send_photo = fake_send_photo  # type: ignore[method-assign]
    bot.edit_caption = fake_edit_caption  # type: ignore[method-assign]
    bot.save_file = fake_save_file  # type: ignore[method-assign]

    async def fake_edit(chat_id, message_id, text, reply_markup=None, parse_mode=None):
        bot.edits.append((text, reply_markup))
        return True

    async def fake_answer(callback_id, text, **kwargs):
        bot.answers.append(text)
        bot.alerts.append(bool(kwargs.get("alert")))

    async def fake_delete(chat_id, message_id):
        return None

    bot.send = fake_send  # type: ignore[method-assign]
    bot.edit_message = fake_edit  # type: ignore[method-assign]
    bot._answer = fake_answer  # type: ignore[method-assign]
    bot.delete_message = fake_delete  # type: ignore[method-assign]
    return bot


def _message(bot, user_id, text, message_id=50):
    asyncio.run(
        bot.handle_update(
            {"message": {"message_id": message_id, "chat": {"id": user_id},
                         "from": {"id": user_id}, "text": text}}
        )
    )


def _callback(bot, user_id, data, message_id=60):
    asyncio.run(
        bot.handle_update(
            {"callback_query": {
                "id": "cb1", "from": {"id": user_id}, "data": data,
                "message": {"message_id": message_id, "chat": {"id": user_id}},
            }}
        )
    )


def _buttons(markup):
    return [row for row in (markup or {}).get("inline_keyboard", [])]


def _flat(markup):
    return [button for row in _buttons(markup) for button in row]


def test_start_routes_owner_and_customer_by_user_id(app):
    bot = _bot(app)
    # The forwarder funnel is reached through the hub's «سامانه فورواردر»
    # section, so the funnel itself is opened directly here.
    asyncio.run(bot.control_panel.start(CUSTOMER, CUSTOMER))
    # A brand-new user gets the branded welcome, then the identity prompt.
    assert any("خوش آمدید" in text for text, _markup in bot.sent)
    text, markup = bot.sent[-1]
    assert "نام و نام خانوادگی" in text
    assert not any(b.get("callback_data", "").startswith("adm:") for b in _flat(markup))

    _message(bot, ADMIN, "/start")
    text, markup = bot.sent[-1]
    assert "کنترل‌پنل مدیریت کل" in text
    callbacks = [b.get("callback_data") for b in _flat(markup)]
    assert callbacks == [
        "adm:customers", "adm:review", "adm:payq", "adm:paycfg", "adm:plans",
        "adm:subs", "adm:monitor", "adm:tunnel", "adm:subbots", "adm:login",
        "hub:adm", "adm:channel",
        "adm:ai", "adm:update", "adm:kill",
    ]


def test_customer_cannot_run_admin_callbacks(app):
    bot = _bot(app)
    before = len(bot.sent)
    _callback(bot, CUSTOMER, "adm:kill:on")
    assert bot.answers[-1] == "⛔ دسترسی غیرمجاز"
    assert bot.alerts[-1] is True
    assert len(bot.sent) == before  # no admin screen or message is sent
    assert app.state.is_global_stop() is False


def test_admin_plans_are_glass_and_show_price(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    _callback(bot, ADMIN, "adm:plans")
    text, markup = bot.edits[-1]
    assert "بسته‌ها و تعرفه‌ها" in text
    labels = [b["text"] for b in _flat(markup)]
    assert any("پایه" in label for label in labels)
    # Price, group ceiling and the duration variants live in the message.
    assert "4,000,000 تومان" in text and "10,000,000 تومان" in text
    assert "گروه: 30" in text and "گروه: 40" in text
    assert "3 ماهه" in " ".join(labels)
    assert any(b.get("callback_data") == "adm:plan:basic" for b in _flat(markup))
    assert any(b.get("callback_data") == "adm:home" for b in _flat(markup))

    _callback(bot, ADMIN, "adm:plan:basic")
    text, markup = bot.edits[-1]
    assert "سقف گروه مجاز" in text and "سهمیهٔ روزانه" in text
    callbacks = [b.get("callback_data") for b in _flat(markup)]
    assert "adm:plan:edit:basic" in callbacks
    assert "adm:plan:off:basic" in callbacks
    assert "adm:plans" in callbacks


def _make_customer(app, user_id=CUSTOMER, credits=0):
    """A legacy owner-managed customer: the funnel does not retro-lock it."""
    from mpp.database.models import Customer

    customer = app.customers.create_customer(
        "cust-1", display_name="مشتری تست", initial_credits=credits,
        plan_code="basic",
    )
    app.onboarding.set_telegram_user_id(int(customer["id"]), str(user_id))
    app.customers.update_profile(
        int(customer["id"]), phone_number="+989120000002", actor="test"
    )
    with app.db.session() as session:
        session.get(Customer, int(customer["id"])).onboarding_required = False
        session.commit()
    return customer


def test_customer_plan_purchase_uses_balance_and_activation(app):
    _make_customer(app, credits=0)
    bot = _bot(app)
    _callback(bot, CUSTOMER, "cust:plans")
    text, markup = bot.edits[-1]
    assert "پلن‌های فعال" in text
    assert any(b.get("callback_data") == "cust:home" for b in _flat(markup))

    _callback(bot, CUSTOMER, "cust:plan:basic")
    detail_text, detail_markup = bot.edits[-1]
    assert "قیمت: 4,000,000 تومان" in detail_text
    assert any(
        b.get("callback_data") == "cust:plan:pay:basic" for b in _flat(detail_markup)
    )

    _callback(bot, CUSTOMER, "cust:plan:buy:basic")
    text, _ = bot.edits[-1]
    assert "اعتبار کافی نیست" in text

    customer = app.customers.list_customers()[0]
    app.customers.adjust_credits(int(customer["id"]), 5_000_000, "شارژ تست")
    _callback(bot, CUSTOMER, "cust:plan:buy:basic")
    text, markup = bot.edits[-1]
    assert "برای حساب شما فعال شد" in text
    assert app.customers.get_customer(int(customer["id"]))["plan_code"] == "basic"
    assert app.customers.get_customer(int(customer["id"]))["balance"] == 1_000_000


def test_customer_onboarding_view_has_two_slots_and_back(app):
    _make_customer(app)
    bot = _bot(app)
    _callback(bot, CUSTOMER, "cust:onb")
    text, markup = bot.edits[-1]
    assert "اسلات 1" in text and "اسلات 2" in text
    callbacks = [b.get("callback_data") for b in _flat(markup)]
    assert "cust:onb:slot:1" in callbacks and "cust:onb:slot:2" in callbacks
    assert "cust:home" in callbacks


def test_every_screen_answers_callback_and_has_back(app):
    bot = _bot(app)
    _message(bot, ADMIN, "/start")
    for data in ("adm:plans", "adm:monitor", "adm:tunnel", "adm:kill"):
        before = len(bot.answers)
        _callback(bot, ADMIN, data)
        assert len(bot.answers) == before + 1
        assert any(
            b.get("callback_data") == "adm:home"
            for b in _flat(bot.edits[-1][1])
        )
    _callback(bot, ADMIN, "adm:plan:basic")
    assert any(
        b.get("callback_data") == "adm:plans" for b in _flat(bot.edits[-1][1])
    )


def test_customer_cannot_open_admin_plan_screens(app):
    _make_customer(app)
    bot = _bot(app)
    _callback(bot, CUSTOMER, "adm:plans")
    assert bot.answers[-1] == "⛔ دسترسی غیرمجاز"
    assert not bot.edits
    assert not bot.sent


def test_bound_customer_start_shows_plan_and_channel_check_is_inline(app):
    _make_customer(app)
    bot = _bot(app)
    asyncio.run(bot.control_panel.start(CUSTOMER, CUSTOMER))
    text, markup = bot.sent[-1]
    assert "پنل کاربری مشتری" in text
    assert "پلن: basic" in text
    assert any(b.get("callback_data") == "cust:channelcheck" for b in _flat(markup))

    _callback(bot, CUSTOMER, "cust:channelcheck")
    text, markup = bot.edits[-1]
    assert "عضویت" in text
    assert any(b.get("callback_data") == "cust:home" for b in _flat(markup))
    assert bot.answers[-1] == "✅"
