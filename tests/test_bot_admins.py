from __future__ import annotations

import asyncio

import pytest

from mpp.admin import AdminBot
from mpp.bot_admins import BotAdminError


def _new_bot(app, name: str = "assistant") -> int:
    created = app.bots.add(
        name, "123456:AAbbCCddEEffGG", actor="test",
        verification={"ok": True, "username": name},
    )
    assert created["verified"] is True
    return int(created["id"])


def _menu_bot(app, account_id: int) -> tuple[AdminBot, list[str]]:
    bot = AdminBot("123456:AAbbCCddEEffGG", [1], app, account_id=account_id)
    sent: list[str] = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        sent.append(text)

    bot.send = fake_send  # type: ignore[method-assign]
    return bot, sent


def test_service_adds_removes_and_validates(app):
    account_id = _new_bot(app)
    assert app.bot_admins.list_ids(account_id) == []
    assert app.bot_admins.add(account_id, " 777 ") == {
        "account_id": account_id,
        "telegram_user_id": "777",
    }
    # A duplicate is a no-op, not a second row.
    app.bot_admins.add(account_id, "777")
    assert app.bot_admins.list_ids(account_id) == ["777"]
    with pytest.raises(BotAdminError):
        app.bot_admins.add(account_id, "not-a-number")
    assert app.bot_admins.remove(account_id, "777") is True
    assert app.bot_admins.remove(account_id, "777") is False
    assert app.bot_admins.list_ids(account_id) == []


def test_extra_admin_sees_the_menu_of_only_its_bot(app):
    first = _new_bot(app, "first")
    second = _new_bot(app, "second")
    app.bot_admins.add(first, "777")

    allowed, sent = _menu_bot(app, first)
    asyncio.run(
        allowed.handle_update(
            {"message": {"chat": {"id": 777}, "from": {"id": 777}, "text": "/start"}}
        )
    )
    assert sent and "پنل شیشه‌ای" in sent[-1]

    # The same numeric ID on another bot is still a stranger.
    other, other_sent = _menu_bot(app, second)
    asyncio.run(
        other.handle_update(
            {"message": {"chat": {"id": 777}, "from": {"id": 777}, "text": "/start"}}
        )
    )
    # A stranger gets the public welcome, never the glass menu.
    assert other_sent and "پنل شیشه‌ای" not in other_sent[-1]


def test_only_the_owner_can_add_or_remove_managers(app):
    account_id = _new_bot(app)
    app.bot_admins.add(account_id, "777")
    bot, sent = _menu_bot(app, account_id)

    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 777}, "from": {"id": 777},
                         "text": "/addadmin 888"}}
        )
    )
    assert "فقط مالک" in sent[-1]
    assert app.bot_admins.list_ids(account_id) == ["777"]

    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/addadmin 888"}}
        )
    )
    assert "888" in sent[-1]
    assert app.bot_admins.list_ids(account_id) == ["777", "888"]

    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/deladmin 888"}}
        )
    )
    assert app.bot_admins.list_ids(account_id) == ["777"]


def test_every_active_bot_gets_a_panel_spec(app):
    # Auto-enrolment turns every added token into a sub-bot (which owns
    # getUpdates for its token); this test covers the panel-poller rule itself.
    app.bots.on_added = None
    account_id = _new_bot(app)
    specs = app._panel_specs(manager_token="another:token")
    assert any(spec[0] == account_id for spec in specs)
    # Disabled bots are skipped, so their token is never long-polled.
    app.bots.toggle(account_id, False)
    assert all(spec[0] != account_id for spec in app._panel_specs(manager_token="another:token"))
