"""Phase 5 - the 18 mandatory acceptance scenarios (offline, no network).

Each test maps 1:1 to the numbered list in the phase-5 plan:

 1. real forward of text with source attribution
 2. album forwarded as one complete batch
 3. video/file media forwarded without re-encoding
 4. no historical backlog on the first collector run
 5. exact 15s / 60s batch gaps
 6. strict serial order (one send at a time)
 7. 10:00-22:00 activity window
 8. VPN drop in the middle of a batch stops publishing immediately
 9. VPN return continues from the same point without duplicates
10. FloodWait seconds honoured and only that account paused
11. repeated hard failure pauses the account and raises an alert
12. unknown_result waits for an explicit manager decision
13. restart never duplicates or loses a delivery
14. queue survives a long outage (durable, no TTL)
15. destination permission cache is really used and expires
16. backup / restore boots in GLOBAL_STOP and keeps published rows
17. panel: add source/destination, pause/resume
18. native Windows autostart tasks + single-instance guard
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from pathlib import Path

from mpp.admin import AdminBot
from mpp.app import App, restore_backup
from mpp.core import IncomingMedia, IncomingMessage, Route
from mpp.core.platforms_result import PublishResult
from mpp.database import (
    Account,
    Delivery,
    Destination,
    Message,
    PublicationJob,
    Source,
)
from mpp.database.clock import utcnow
from mpp.platforms.base import BaseAdapter, PreflightResult
from mpp.security import SingleInstance
from tests.conftest import ingest

# --------------------------------------------------------------- helpers

class FakeTelegram(BaseAdapter):
    """Offline Telegram adapter that records forwards instead of sending."""

    platform = "telegram"
    supports_forward = True

    def __init__(self, *, result=None, permission="permitted", forward_error=None):
        super().__init__(True)
        self.result = result
        self.permission = permission
        self.forward_error = forward_error
        self.forwarded = []
        self.sent = []
        self.permission_calls = 0

    async def preflight(self, destination_external_id, operation_type, has_caption=False):
        return PreflightResult(True)

    async def check_permission(self, destination_external_id):
        self.permission_calls += 1
        return self.permission

    async def forward(self, request):
        self.forwarded.append(request)
        if self.forward_error is not None:
            raise self.forward_error
        return self.result or PublishResult(
            status="published", remote_id=f"fwd-{len(self.forwarded)}"
        )

    async def send(self, request):
        self.sent.append(request)
        return self.result or PublishResult(status="published", remote_id="copy")


def _topology(app, *, source="@source-channel", destination="@dest-group",
              label="tg-bot"):
    with app.db.session() as session:
        source_row = Source(
            platform="telegram", external_id=source, title="src",
            kind="channel", permission_status="permitted",
        )
        account = Account(platform="telegram", label=label, kind="bot", status="active")
        session.add_all([source_row, account])
        session.flush()
        dest = Destination(
            platform="telegram", external_id=destination, title=destination,
            kind="group", assigned_account_id=account.id, enabled=True,
        )
        session.add(dest)
        session.commit()
        return source_row.id, account.id, dest.id


def _enqueue(app, source_id, dest_id, account_id, *, ids=(11,), text="متن اصلی",
             suffix="1", media=None, claim=True):
    ingested = app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id=f"{ids[0]}-{suffix}",
            date=utcnow(),
            text=text,
            media=list(media or []),
            raw={"ids": list(ids)},
        )
    )
    app.queue.enqueue(ingested.message_id, [Route(dest_id, "channel_post")])
    if not claim:
        return ingested.message_id
    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    return claimed


def _telegram_delivery(app, *, ids=(11,), suffix="1", text="متن اصلی", media=None):
    source_id, account_id, dest_id = _topology(app, label=f"tg-{suffix}")
    return _enqueue(
        app, source_id, dest_id, account_id,
        ids=ids, text=text, suffix=suffix, media=media,
    )


def _published(app) -> int:
    with app.db.session() as session:
        return session.query(Delivery).filter(Delivery.status == "published").count()


def _mock_destination_id(app) -> int:
    with app.db.session() as session:
        dest = (
            session.query(Destination)
            .filter(Destination.external_id == "@mock-channel")
            .one()
        )
        return dest.id


def _bot(app):
    bot = AdminBot("token", [1], app)
    sent: list[str] = []
    answered: list[str] = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        sent.append(text)

    async def fake_answer(callback_id, text):
        answered.append(text)

    bot.send = fake_send  # type: ignore[method-assign]
    bot._answer = fake_answer  # type: ignore[method-assign]
    return bot, sent, answered


# ------------------------------------------------------------ 1..3 forward

def test_scenario_01_text_is_forwarded_with_source_attribution(app):
    fake = FakeTelegram()
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, ids=(101,), suffix="s1")

    assert asyncio.run(app.delivery.process(claimed)) == "published"

    assert len(fake.forwarded) == 1
    assert fake.sent == [], "a real forward must never be replaced by a copy"
    request = fake.forwarded[0]
    assert request.source_ref == "@source-channel"
    assert request.source_message_ids == (101,)
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "published"
        assert row.remote_id == "fwd-1"


def test_scenario_02_album_is_forwarded_as_one_complete_batch(app):
    ids = (201, 202, 203)
    fake = FakeTelegram()
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, ids=ids, suffix="s2")
    assert asyncio.run(app.delivery.process(claimed)) == "published"
    assert len(fake.forwarded) == 1
    assert fake.forwarded[0].source_message_ids == ids, "all album items in one call"


def test_scenario_03_video_is_forwarded_without_conversion(app):
    payload = b"\x00\x00\x00\x18ftypmp42video-bytes" * 200
    media = IncomingMedia(payload, "clip.mp4", "video/mp4", 0, 0)
    fake = FakeTelegram()
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, ids=(301,), suffix="s3", media=[media])

    assert asyncio.run(app.delivery.process(claimed)) == "published"

    request = fake.forwarded[0]
    assert request.media_path is None
    assert request.media_paths == ()
    with app.db.session() as session:
        message = session.get(Message, claimed.message_id)
        asset = message.media_assets[0]
        stored = Path(asset.storage_path).read_bytes()
    assert stored == payload, "forwarding must not re-encode or replace the file"


# -------------------------------------------------------------- 4 first run

class _CollectorClient:
    def __init__(self, newest):
        self.newest = newest

    async def get_entity(self, entity):
        return entity

    async def iter_messages(self, entity, limit=None, min_id=0, max_id=0):
        if self.newest.id > min_id:
            yield self.newest


class _CollectorAdapter:
    enabled = True

    def __init__(self, newest):
        self.client = _CollectorClient(newest)

    async def _get_client(self):
        return self.client


def test_scenario_04_first_bot_poll_anchors_instead_of_backfilling(app):
    from mpp.config import TelegramConfig

    app.config = __import__("dataclasses").replace(
        app.config,
        telegram=TelegramConfig(bot_enabled=True, bot_token="123:token"),
    )
    app.bot_poller = __import__(
        "mpp.collectors.telegram_updates", fromlist=["BotUpdatePoller"]
    ).BotUpdatePoller(app)

    class FakeAdapter:
        enabled = True

        async def get_updates(self, **kwargs):
            return {"ok": True, "result": [{"update_id": 900, "channel_post": {}}]}

    app.bot_poller.adapter = FakeAdapter()
    assert asyncio.run(app.bot_poller._bootstrap_offset()) == 901
    assert app.queue.stats()["pending"] == 0
    assert app.bot_poller._get_setting("telegram_update_offset") == 901


# ------------------------------------------------------- 5..7 cadence/order

def test_scenario_05_batch_gaps_are_15s_and_60s(app):
    app.seed_demo(count=7)
    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 7:
            app.scheduler.request_stop()

    app.scheduler.in_window = lambda now=None: True
    app.scheduler._sleep_interruptible = fake_sleep
    asyncio.run(app.scheduler.run_forever())

    assert sleeps[:4] == [15.0, 15.0, 15.0, 15.0]
    assert sleeps[4] == 60.0, "after every 5 real sends wait a full minute"
    assert sleeps[5] == 15.0
    assert _published(app) == 7


def test_scenario_06_delivery_is_strictly_serial_and_ordered(app):
    app.seed_demo(count=4)
    order: list[int] = []
    active = 0
    max_active = 0
    original = app.delivery.process

    async def wrapped(claimed):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        order.append(claimed.delivery_id)
        await asyncio.sleep(0.01)
        try:
            return await original(claimed)
        finally:
            active -= 1

    app.delivery.process = wrapped

    async def fake_sleep(seconds):
        if len(order) >= 4:
            app.scheduler.request_stop()

    app.scheduler.in_window = lambda now=None: True
    app.scheduler._sleep_interruptible = fake_sleep
    asyncio.run(app.scheduler.run_forever())

    assert len(order) == 4
    assert max_active == 1, "never two sends at the same time"
    assert order == sorted(order), "queue order is preserved"


def test_scenario_07_activity_window_blocks_outside_10_22(app):
    from mpp.config import SchedulerConfig

    app.scheduler.config = SchedulerConfig(window_enabled=True)
    app.seed_demo(count=1)
    assert app.scheduler.in_window(datetime(2026, 1, 1, 9, 59)) is False
    assert app.scheduler.in_window(datetime(2026, 1, 1, 10, 0)) is True
    assert app.scheduler.in_window(datetime(2026, 1, 1, 21, 59)) is True
    assert app.scheduler.in_window(datetime(2026, 1, 1, 22, 0)) is False

    app.scheduler.clock = lambda: datetime(2026, 1, 1, 9, 59)
    assert asyncio.run(app.scheduler.run_once()) == 0
    app.scheduler.clock = lambda: datetime(2026, 1, 1, 22, 0)
    assert asyncio.run(app.scheduler.run_once()) == 0
    assert app.queue.stats()["pending"] == 1

    app.scheduler.clock = lambda: datetime(2026, 1, 1, 10, 0)
    assert asyncio.run(app.scheduler.run_once()) == 1
    assert app.queue.stats()["pending"] == 0


# ------------------------------------------------------------ 8..9 VPN/kill

def test_scenario_08_vpn_drop_stops_the_batch_immediately(app):
    app.seed_demo(count=3)
    polls = 0

    async def fake_sleep(seconds):
        nonlocal polls
        if _published(app) >= 2 and not app.state.is_global_stop():
            app.set_global_stop(True)  # VPN route is no longer safe
        if app.state.is_global_stop():
            polls += 1
            if polls >= 2:
                app.scheduler.request_stop()

    app.scheduler.in_window = lambda now=None: True
    app.scheduler._sleep_interruptible = fake_sleep
    asyncio.run(app.scheduler.run_forever())

    assert _published(app) == 2
    assert app.queue.stats()["pending"] == 1, "third send must wait, not fail"


def test_scenario_09_vpn_return_resumes_without_duplicates(app, source_id):
    message = ingest(app, source_id, suffix="vpn")
    dest_id = _mock_destination_id(app)
    app.queue.enqueue(message.message_id, [Route(dest_id, "channel_post")])
    with app.db.session() as session:
        account_id = session.get(Destination, dest_id).assigned_account_id

    app.set_global_stop(True)
    first = app.queue.claim_next(account_id)
    assert first is not None
    assert asyncio.run(app.delivery.process(first)) == "pending"
    with app.db.session() as session:
        row = session.get(Delivery, first.delivery_id)
        assert row.status == "pending"
        assert row.attempts == 0, "a local VPN stop must not spend an attempt"
    assert app.queue.claim_next(account_id) is None, "still pending, not resent blindly"
    assert _published(app) == 0

    app.set_global_stop(False)
    with app.db.session() as session:
        row = session.get(Delivery, first.delivery_id)
        assert row.not_before is not None, "claim is rested briefly, not lost"
        row.not_before = None  # VPN came back after the short local backoff
        session.commit()
    second = app.queue.claim_next(account_id)
    assert second is not None
    assert second.delivery_id == first.delivery_id
    assert asyncio.run(app.delivery.process(second)) == "published"
    assert _published(app) == 1


# -------------------------------------------------------------- 10..11 errors

def test_scenario_10_flood_wait_seconds_are_honoured(app):
    fake = FakeTelegram(
        result=PublishResult(
            status="failed", error_code="FLOOD_WAIT",
            error_text="Too Many Requests: retry after 42", retry_after=42,
        )
    )
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, ids=(401,), suffix="s10")
    started = utcnow()

    assert asyncio.run(app.delivery.process(claimed)) == "pending"

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "pending"
        assert row.last_error_code == "FLOOD_WAIT"
        delta = (row.not_before - started).total_seconds()
        assert 35 <= delta <= 50, f"retry_after=42 not honoured (got {delta})"
        account = session.get(Account, claimed.account_id)
        assert account.flood_until is not None
    assert app.queue.claim_next(claimed.account_id) is None


def test_scenario_11_repeated_failure_pauses_account_and_alerts(app):
    fake = FakeTelegram(
        result=PublishResult(
            status="failed", error_code="NETWORK_ERROR",
            error_text="connection reset",
        )
    )
    app.adapters["telegram:bot"] = fake
    app.delivery.max_attempts = 2
    claimed = _telegram_delivery(app, ids=(501,), suffix="s11")

    assert asyncio.run(app.delivery.process(claimed)) == "pending"
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        row.not_before = None
        session.commit()
    second = app.queue.claim_next(claimed.account_id)
    assert second is not None
    assert asyncio.run(app.delivery.process(second)) == "failed"

    paused = app.queue.paused_accounts()
    assert [item["account_id"] for item in paused] == [claimed.account_id]
    codes = {alert["code"] for alert in app.check_alerts()}
    assert "ACCOUNT_PAUSED" in codes
    assert app.queue.claim_next(claimed.account_id) is None


# ---------------------------------------------------------- 12 unknown_result

def test_scenario_12_unknown_result_needs_manager_decision(app):
    fake = FakeTelegram(forward_error=RuntimeError("connection reset after send"))
    app.adapters["telegram:bot"] = fake
    claimed = _telegram_delivery(app, ids=(601,), suffix="s12")

    assert asyncio.run(app.delivery.process(claimed)) == "unknown_result"
    assert app.queue.claim_next(claimed.account_id) is None, "never auto-retried"
    rows = app.unknown_rows()
    assert [row["id"] for row in rows] == [claimed.delivery_id]

    bot, sent, answered = _bot(app)
    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/unknown"}}
        )
    )
    assert any(str(claimed.delivery_id) in text for text in sent)

    asyncio.run(
        bot.handle_update(
            {
                "callback_query": {
                    "id": "cb1", "from": {"id": 1},
                    "message": {"chat": {"id": 1}},
                    "data": f"unk_sent:{claimed.delivery_id}",
                }
            }
        )
    )
    assert any("ثبت" in text for text in answered)
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "published"
        assert row.remote_id == "confirmed-by-manager"


# --------------------------------------------------------- 13..14 persistence

def test_scenario_13_restart_loses_nothing_and_duplicates_nothing(app):
    app.seed_demo(count=3)
    assert asyncio.run(app.scheduler.run_once(force=True)) == 1
    with app.db.session() as session:
        rows = session.query(Delivery).order_by(Delivery.id).all()
        assert [row.status for row in rows] == ["published", "pending", "pending"]
        rows[1].status = "publishing"  # process died mid-send
        interrupted_id = rows[1].id
        session.commit()

    recovered = app.state.recover()
    assert recovered["publishing_to_unknown"] == 1
    with app.db.session() as session:
        row = session.get(Delivery, interrupted_id)
        assert row.status == "unknown_result"
        assert row.last_error_code == "INTERRUPTED_BY_RESTART"

    assert asyncio.run(app.scheduler.run_once(force=True)) == 1
    with app.db.session() as session:
        rows = session.query(Delivery).order_by(Delivery.id).all()
        assert [row.status for row in rows] == [
            "published", "unknown_result", "published"
        ]
    assert app.adapters["mock"]._counter == 2, "one send per message, no duplicates"


def test_scenario_14_queue_survives_a_long_outage(app, config, source_id):
    message = ingest(app, source_id, suffix="durable")
    dest_id = _mock_destination_id(app)
    app.queue.enqueue(message.message_id, [Route(dest_id, "channel_post")])
    assert app.queue.ttl is None, "queue has no TTL by default"

    with app.db.session() as session:
        job = session.query(PublicationJob).order_by(PublicationJob.id.desc()).first()
        assert job.expires_at is None

    fresh = App(config, configure_logs=False)
    try:
        assert fresh.queue.stats()["pending"] == 1
        assert asyncio.run(fresh.scheduler.run_once(force=True)) == 1
        assert fresh.queue.stats()["pending"] == 0
    finally:
        fresh.close()


# ------------------------------------------------------------- 15 permission

def test_scenario_15_permission_cache_is_used_and_expires(app, monkeypatch):
    fake = FakeTelegram()
    app.adapters["telegram:bot"] = fake
    source_id, account_id, dest_id = _topology(app, label="tg-s15")
    first = _enqueue(app, source_id, dest_id, account_id, ids=(701,), suffix="a")
    second = _enqueue(app, source_id, dest_id, account_id, ids=(702,), suffix="b")
    assert app.delivery._permission_ttl() == 3600.0

    assert asyncio.run(app.delivery.process(first)) == "published"
    assert asyncio.run(app.delivery.process(second)) == "published"
    assert fake.permission_calls == 1, "second delivery must reuse the cached verdict"

    now = time.monotonic()
    monkeypatch.setattr("mpp.core.delivery_manager.time.monotonic", lambda: now + 3601)
    third = _enqueue(app, source_id, dest_id, account_id, ids=(703,), suffix="c")
    assert asyncio.run(app.delivery.process(third)) == "published"
    assert fake.permission_calls == 2, "expired verdict is checked again"


# ---------------------------------------------------------- 16 backup/restore

def test_scenario_16_restore_boots_in_global_stop_and_keeps_published(app, config, source_id):
    asyncio.run(app.run_demo(count=1))
    second = ingest(app, source_id, suffix="restore")
    dest_id = _mock_destination_id(app)
    app.queue.enqueue(second.message_id, [Route(dest_id, "channel_post")])
    record = app.create_backup("manual")

    with app.db.session() as session:
        pending = session.query(Delivery).filter(Delivery.status == "pending").one()
        pending.status = "publishing"
        session.commit()

    result = restore_backup(config, Path(record["path"]))
    assert result["global_stop"] is True
    assert result["queue"]["publishing"] == 0

    fresh = App(config, configure_logs=False)
    try:
        assert fresh.state.is_global_stop() is True
        assert asyncio.run(fresh.scheduler.run_tick()) == 0
        stats = fresh.queue.stats()
        assert stats["by_status"].get("published", 0) >= 1
        assert stats["needs_manager_review"] == 1
        with fresh.db.session() as session:
            row = (
                session.query(Delivery)
                .filter(Delivery.status == "needs_manager_review")
                .one()
            )
            assert row.last_error_code == "RESTORE_REVIEW"
    finally:
        fresh.close()


# ------------------------------------------------------------------ 17 panel

def test_scenario_17_panel_adds_topology_and_pauses_resumes(app, source_id):
    bot, _sent, _answered = _bot(app)
    asyncio.run(
        bot.handle_update({
            "message": {"chat": {"id": 1}, "from": {"id": 1},
                        "text": "/addsource @panel-source کانال پنل"}
        })
    )
    assert any(row["external_id"] == "@panel-source" for row in app.sources_overview())

    account_id = app.accounts_overview()[0]["id"]
    asyncio.run(
        bot.handle_update({
            "message": {"chat": {"id": 1}, "from": {"id": 1},
                        "text": f"/adddest @panel-group {account_id} گروه پنل"}
        })
    )
    assert any(row["external_id"] == "@panel-group" for row in app.destinations_overview())

    message = ingest(app, source_id, suffix="panel")
    dest_id = _mock_destination_id(app)
    app.queue.enqueue(message.message_id, [Route(dest_id, "channel_post")])

    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/pause"}}
        )
    )
    assert app.state.is_global_stop() is True
    assert asyncio.run(app.scheduler.run_tick()) == 0
    assert app.queue.stats()["pending"] == 1

    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/resume"}}
        )
    )
    assert app.state.is_global_stop() is False
    assert asyncio.run(app.scheduler.run_tick()) == 1
    assert app.queue.stats()["pending"] == 0


# ------------------------------------------------------- 18 Windows autostart

def test_scenario_18_windows_autostart_tasks_and_single_instance(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts" / "windows" / "register_tasks.ps1").read_text(
        encoding="utf-8"
    )
    assert "New-ScheduledTaskTrigger -AtLogOn" in script, "engine starts at logon"
    assert "MultiPlatformPublisher-Engine" in script
    assert "-m mpp run" in script
    assert 'New-ScheduledTaskTrigger -Daily -At "09:30"' in script
    assert "MultiPlatformPublisher-DailyBackup" in script
    assert "-m mpp backup --kind scheduled" in script
    assert "-RestartCount 5" in script
    assert "-ExecutionTimeLimit ([TimeSpan]::Zero)" in script

    lock = tmp_path / "mpp-phase5.lock"
    first = SingleInstance("phase5", lock_path=lock)
    assert first.acquire() is True
    second = SingleInstance("phase5", lock_path=lock)
    assert second.acquire() is False, "a second engine must not start"
    first.release()
    third = SingleInstance("phase5", lock_path=lock)
    assert third.acquire() is True
    third.release()
