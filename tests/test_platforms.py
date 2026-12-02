from __future__ import annotations

import asyncio

from mpp.config import InstagramConfig
from mpp.platforms import InstagramAdapter, TelegramAPIError, TelegramBotAdapter


def test_instagram_story_caption_reason():
    adapter = InstagramAdapter(InstagramConfig(enabled=True, allow_external_staging_url=False))
    with_caption = asyncio.run(adapter.preflight("x", "story", has_caption=True))
    assert with_caption.code == "STORY_CAPTION_NOT_SUPPORTED_NATIVELY"

    without_caption = asyncio.run(adapter.preflight("x", "story", has_caption=False))
    assert without_caption.code == "BLOCKED_BY_STORAGE_POLICY"


def test_instagram_feed_blocked_by_storage_policy():
    adapter = InstagramAdapter(InstagramConfig(enabled=True, allow_external_staging_url=False))
    result = asyncio.run(adapter.preflight("x", "channel_post", has_caption=True))
    assert result.code == "BLOCKED_BY_STORAGE_POLICY"


def test_telegram_permission_admin(monkeypatch):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        if method == "getChatMember":
            return {
                "ok": True,
                "result": {"status": "administrator", "can_post_messages": True},
            }
        return {"ok": True, "result": {}}

    monkeypatch.setattr(adapter, "_request", fake_request)
    assert asyncio.run(adapter.check_permission("@channel")) == "permitted"


def test_telegram_permission_member_denied(monkeypatch):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        return {"ok": True, "result": {"status": "member"}}

    monkeypatch.setattr(adapter, "_request", fake_request)
    assert asyncio.run(adapter.check_permission("@channel")) == "denied"


def test_telegram_group_member_can_post(monkeypatch):
    """A bot added to a group as a plain member may send there."""
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        if method == "getChatMember":
            return {"ok": True, "result": {"status": "member"}}
        if method == "getChat":
            return {"ok": True, "result": {"type": "supergroup"}}
        return {"ok": True, "result": {}}

    monkeypatch.setattr(adapter, "_request", fake_request)
    assert asyncio.run(adapter.check_permission("@group")) == "permitted"


def test_telegram_group_admin_can_post_without_channel_post_flag(monkeypatch):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        if method == "getChatMember":
            return {"ok": True, "result": {"status": "administrator"}}
        if method == "getChat":
            return {"ok": True, "result": {"type": "supergroup"}}
        return {"ok": True, "result": {}}

    monkeypatch.setattr(adapter, "_request", fake_request)
    assert asyncio.run(adapter.check_permission("@group")) == "permitted"


def test_telegram_source_requires_administrator_not_member(monkeypatch):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 42}}
        return {"ok": True, "result": {"status": "member"}}

    monkeypatch.setattr(adapter, "_request", fake_request)
    verdict, reason = asyncio.run(adapter.check_source_access("@source"))
    assert verdict == "denied"
    assert "admin required" in reason


def test_telegram_album_partial_forward_needs_review(monkeypatch):
    adapter = TelegramBotAdapter("token")

    def fake_request(method, fields=None, files=None):
        return {"ok": True, "result": [{"message_id": 1}]}

    monkeypatch.setattr(adapter, "_request", fake_request)
    from mpp.core.delivery_manager import SendRequest

    request = SendRequest(
        text="", caption="x", media_path=None, mime_type="",
        destination_platform="telegram", destination_external_id="@dest",
        operation_type="channel_post", source_ref="@source",
        source_message_ids=(10, 11),
    )
    result = asyncio.run(adapter.forward(request))
    assert result.status == "needs_manager_review"
    assert result.error_code == "FORWARD_PARTIAL"


def test_telegram_flood_wait_maps_to_retry():
    adapter = TelegramBotAdapter("token")
    result = adapter._error_result(
        TelegramAPIError("Too Many Requests", 429, {"retry_after": 17})
    )
    assert result.status == "failed"
    assert result.error_code == "FLOOD_WAIT"
    assert result.retry_after == 17


def test_telegram_bad_request_needs_review():
    adapter = TelegramBotAdapter("token")
    result = adapter._error_result(TelegramAPIError("chat not found", 400))
    assert result.status == "needs_manager_review"
    assert result.error_code == "DESTINATION_INVALID"


def test_telegram_source_deleted_is_terminal_failure():
    adapter = TelegramBotAdapter("token")
    result = adapter._error_result(
        TelegramAPIError("Bad Request: message to forward not found", 400)
    )
    assert result.status == "failed"
    assert result.error_code == "FORWARD_SOURCE_DELETED"


def test_telegram_bot_removed_needs_review():
    adapter = TelegramBotAdapter("token")
    result = adapter._error_result(
        TelegramAPIError("Forbidden: bot was kicked from the group chat", 403)
    )
    assert result.status == "needs_manager_review"
    assert result.error_code == "BOT_REMOVED"


def test_telegram_server_error_is_temporary():
    adapter = TelegramBotAdapter("token")
    result = adapter._error_result(TelegramAPIError("Internal Server Error", 502))
    assert result.status == "failed"
    assert result.error_code == "TELEGRAM_SERVER_ERROR"
