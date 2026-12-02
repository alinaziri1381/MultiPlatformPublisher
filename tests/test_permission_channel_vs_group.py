"""Channel vs group posting rights (the rule that matters in production).

Telegram channels accept posts only from the owner or an administrator with the
posting right. Groups and supergroups accept posts from ordinary members, so an
admin role must NOT be required there. These tests pin that difference for both
the Bot API adapter and the personal-account (Telethon) adapter, offline.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace


from mpp.platforms.telegram.user_adapter import TelegramUserAdapter
from mpp.platforms.telegram_bot import TelegramBotAdapter
from tests.conftest import make_config


# --------------------------------------------------------------------- Bot API


def _bot(fake_chat_member: dict, chat_type: str, permissions: dict | None = None):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        if method == "getChatMember":
            return {"ok": True, "result": fake_chat_member}
        if method == "getChat":
            result = {"type": chat_type}
            if permissions is not None:
                result["permissions"] = permissions
            return {"ok": True, "result": result}
        return {"ok": True, "result": {}}

    adapter._request = fake_request
    return adapter


def test_bot_channel_plain_member_is_denied():
    """Membership alone is enough in a group but never in a channel."""
    adapter = _bot({"status": "member"}, chat_type="channel")
    assert asyncio.run(adapter.check_permission("@news")) == "denied"


def test_bot_channel_admin_without_post_right_is_denied():
    adapter = _bot(
        {"status": "administrator", "can_post_messages": False}, chat_type="channel"
    )
    assert asyncio.run(adapter.check_permission("@news")) == "denied"


def test_bot_channel_admin_with_post_right_is_permitted():
    adapter = _bot(
        {"status": "administrator", "can_post_messages": True}, chat_type="channel"
    )
    assert asyncio.run(adapter.check_permission("@news")) == "permitted"


def test_bot_supergroup_plain_member_is_permitted_without_admin():
    adapter = _bot({"status": "member"}, chat_type="supergroup")
    assert asyncio.run(adapter.check_permission("-100123")) == "permitted"


def test_bot_group_with_closed_send_permission_is_denied():
    adapter = _bot(
        {"status": "member"},
        chat_type="group",
        permissions={"can_send_messages": False},
    )
    assert asyncio.run(adapter.check_permission("-100123")) == "denied"


# ----------------------------------------------------------- personal account


class Channel:  # noqa: D101 - name is read by _entity_kind
    def __init__(self, *, broadcast=True, megagroup=False, default_banned_rights=None):
        self.broadcast = broadcast
        self.megagroup = megagroup
        self.default_banned_rights = default_banned_rights
        self.username = ""


class Chat:  # noqa: D101
    def __init__(self, *, default_banned_rights=None):
        self.default_banned_rights = default_banned_rights
        self.username = ""


class UserNotParticipantError(Exception):
    pass


class ChannelParticipant:
    pass


class ChannelParticipantAdmin:
    def __init__(self, post_messages: bool):
        self.admin_rights = SimpleNamespace(post_messages=post_messages)


class ChannelParticipantCreator:
    pass


class _FakeClient:
    def __init__(self, entity, participant):
        self._entity = entity
        self._participant = participant

    async def get_entity(self, reference):
        return self._entity

    async def __call__(self, request):
        if isinstance(self._participant, BaseException):
            raise self._participant
        return SimpleNamespace(participant=self._participant)


def _user_adapter(tmp_path, entity, participant):
    adapter = TelegramUserAdapter(make_config(tmp_path))
    client = _FakeClient(entity, participant)
    adapter._run = lambda action: action(client)  # no network, no session
    return adapter


def test_user_channel_plain_member_is_denied(tmp_path):
    adapter = _user_adapter(tmp_path, Channel(broadcast=True), ChannelParticipant())
    assert asyncio.run(adapter.check_permission("@news")) == "denied"


def test_user_channel_admin_without_post_right_is_denied(tmp_path):
    adapter = _user_adapter(
        tmp_path, Channel(broadcast=True), ChannelParticipantAdmin(post_messages=False)
    )
    assert asyncio.run(adapter.check_permission("@news")) == "denied"


def test_user_channel_admin_with_post_right_is_permitted(tmp_path):
    adapter = _user_adapter(
        tmp_path, Channel(broadcast=True), ChannelParticipantAdmin(post_messages=True)
    )
    assert asyncio.run(adapter.check_permission("@news")) == "permitted"


def test_user_supergroup_plain_member_is_permitted(tmp_path):
    adapter = _user_adapter(
        tmp_path, Channel(broadcast=False, megagroup=True), ChannelParticipant()
    )
    assert asyncio.run(adapter.check_permission("-100123")) == "permitted"


def test_user_supergroup_with_closed_send_permission_is_denied(tmp_path):
    muted = SimpleNamespace(send_messages=True)
    adapter = _user_adapter(
        tmp_path,
        Channel(broadcast=False, megagroup=True, default_banned_rights=muted),
        ChannelParticipant(),
    )
    assert asyncio.run(adapter.check_permission("-100123")) == "denied"


def test_user_basic_group_member_is_permitted(tmp_path):
    adapter = _user_adapter(tmp_path, Chat(), ChannelParticipant())
    assert asyncio.run(adapter.check_permission("-100123")) == "permitted"


def test_user_group_where_account_is_not_a_member_is_denied(tmp_path):
    adapter = _user_adapter(
        tmp_path,
        Channel(broadcast=False, megagroup=True),
        UserNotParticipantError("USER_NOT_PARTICIPANT"),
    )
    assert asyncio.run(adapter.check_permission("-100123")) == "denied"
