"""Permanent offline coverage for the REAL forward path.

No network is used: the Bot API adapter's `_request` is replaced, the Telethon
client is replaced by a plain object, and the delivery manager is driven with a
fake Telegram adapter that records what it was asked to forward.
"""

from __future__ import annotations

import asyncio

from mpp.core import IncomingMessage, Route
from mpp.core.delivery_manager import SendRequest
from mpp.core.platforms_result import PublishResult
from mpp.database import Account, Delivery, Destination, Source
from mpp.database.clock import utcnow
from mpp.platforms.base import BaseAdapter, PreflightResult
from mpp.platforms.telegram_bot import TelegramBotAdapter


def _request(source_ids=(11, 12)) -> SendRequest:
    return SendRequest(
        text="متن اصلی",
        caption="متن اصلی",
        media_path=None,
        mime_type="",
        destination_platform="telegram",
        destination_external_id="@dest-group",
        operation_type="channel_post",
        source_ref="@source-channel",
        source_message_ids=tuple(source_ids),
    )


class FakeTelegramAdapter(BaseAdapter):
    """Records forwards; never touches the network."""

    platform = "telegram"
    supports_forward = True

    def __init__(self, forward_result: PublishResult | None = None) -> None:
        super().__init__(True)
        self.forward_result = forward_result
        self.forwarded: list[SendRequest] = []
        self.sent: list[SendRequest] = []

    async def preflight(self, destination_external_id, operation_type, has_caption=False):
        return PreflightResult(True)

    async def check_permission(self, destination_external_id) -> str:
        return "permitted"

    async def forward(self, request):
        self.forwarded.append(request)
        return self.forward_result or PublishResult(status="published", remote_id="fwd-1")

    async def send(self, request):
        self.sent.append(request)
        return PublishResult(status="published", remote_id="sent-1")


def _telegram_delivery(app, suffix: str = "fwd", source_ids=(11, 12)):
    with app.db.session() as session:
        source = Source(platform="telegram", external_id="@source-channel", title="src")
        account = Account(platform="telegram", label="tg-bot", kind="bot")
        session.add_all([source, account])
        session.flush()
        destination = Destination(
            platform="telegram",
            external_id="@dest-group",
            assigned_account_id=account.id,
            enabled=True,
        )
        session.add(destination)
        session.commit()
        source_id, account_id, destination_id = source.id, account.id, destination.id

    ingested = app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id=f"{source_ids[0]}",
            date=utcnow(),
            text="محتوای اصلی",
            media=[],
            raw={"ids": list(source_ids), "grouped_id": 555},
        )
    )
    app.queue.enqueue(ingested.message_id, [Route(destination_id, "channel_post")])
    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    return claimed


# --------------------------------------------------------------- Bot API


def test_bot_api_forward_uses_forward_messages_for_album():
    adapter = TelegramBotAdapter("123:abc")
    calls: list[tuple[str, dict]] = []

    def fake_request(method, fields=None, files=None):
        calls.append((method, dict(fields or {})))
        return {"ok": True, "result": [{"message_id": 500}, {"message_id": 501}]}

    adapter._request = fake_request

    result = asyncio.run(adapter.forward(_request()))

    assert result.status == "published"
    assert result.remote_id == "500,501"
    assert [method for method, _ in calls] == ["forwardMessages"]
    assert calls[0][1] == {
        "chat_id": "@dest-group",
        "from_chat_id": "@source-channel",
        "message_ids": [11, 12],
    }


def test_bot_api_forward_single_uses_forward_message():
    adapter = TelegramBotAdapter("123:abc")
    calls: list[tuple[str, dict]] = []

    def fake_request(method, fields=None, files=None):
        calls.append((method, dict(fields or {})))
        return {"ok": True, "result": {"message_id": 700}}

    adapter._request = fake_request
    result = asyncio.run(adapter.forward(_request(source_ids=(11,))))

    assert result.status == "published"
    assert result.remote_id == "700"
    assert calls == [("forwardMessage", {
        "chat_id": "@dest-group",
        "from_chat_id": "@source-channel",
        "message_id": 11,
    })]


def test_bot_api_forward_without_source_is_refused():
    adapter = TelegramBotAdapter("123:abc")
    result = asyncio.run(adapter.forward(_request(source_ids=())))
    assert result.status == "needs_manager_review"
    assert result.error_code == "FORWARD_SOURCE_MISSING"


# ------------------------------------------------------- delivery manager


def test_delivery_manager_forwards_instead_of_rebuilding(app):
    fake = FakeTelegramAdapter()
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app)

    assert asyncio.run(app.delivery.process(claimed)) == "published"

    assert len(fake.forwarded) == 1
    assert fake.sent == [], "a Telegram delivery must not fall back to a copy"
    forwarded = fake.forwarded[0]
    assert forwarded.source_ref == "@source-channel"
    assert forwarded.source_message_ids == (11, 12)

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "published"
        assert row.remote_id == "fwd-1"


def test_delivery_manager_honours_flood_wait_on_forward(app):
    fake = FakeTelegramAdapter(
        PublishResult(
            status="failed",
            error_code="FLOOD_WAIT",
            error_text="Telegram FloodWait: 30s",
            retry_after=30,
        )
    )
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, suffix="fwd-flood")

    assert asyncio.run(app.delivery.process(claimed)) == "pending"

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "pending"
        assert row.last_error_code == "FLOOD_WAIT"
        assert row.not_before is not None
        account = session.get(Account, row.destination.assigned_account_id)
        assert account.flood_until is not None


class CopyOnlyTelegramAdapter(BaseAdapter):
    """A Telegram adapter that cannot forward (old/limited credentials)."""

    platform = "telegram"
    supports_forward = False

    def __init__(self) -> None:
        super().__init__(True)
        self.sent: list[SendRequest] = []

    async def preflight(self, destination_external_id, operation_type, has_caption=False):
        return PreflightResult(True)

    async def check_permission(self, destination_external_id) -> str:
        return "permitted"

    async def send(self, request):
        self.sent.append(request)
        return PublishResult(status="published", remote_id="sent-1")


def _telegram_review_delivery(app, text: str, source_external_id: str | None = None):
    from mpp.database import PublicationJob

    claimed = _telegram_delivery(app)
    with app.db.session() as session:
        job = session.get(PublicationJob, claimed.job_id)
        job.message.text = text
        if source_external_id is not None:
            job.message.source.external_id = source_external_id
        session.commit()
    return claimed


def test_copy_fallback_reports_missing_forward_adapter(app):
    adapter = CopyOnlyTelegramAdapter()
    app.adapters["telegram:bot"] = adapter
    claimed = _telegram_review_delivery(app, text="x" * 5000)

    assert asyncio.run(app.delivery.process(claimed)) == "needs_manager_review"

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.last_error_code == "CAPTION_TOO_LONG"
        assert "real forward unavailable" in row.last_error_text
        assert "does not support forwarding" in row.last_error_text


def test_copy_fallback_reports_empty_source_ref(app):
    fake = FakeTelegramAdapter()
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_review_delivery(app, text="x" * 5000, source_external_id="")

    assert asyncio.run(app.delivery.process(claimed)) == "needs_manager_review"

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert "real forward unavailable" in row.last_error_text
        assert "source channel reference is empty" in row.last_error_text
