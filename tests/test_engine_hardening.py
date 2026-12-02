"""Regression tests for the hardened forwarding engine.

Covers: error taxonomy, adaptive pacing, idempotent queue enqueue, permanent
errors never being retried, migration safety and the pre-migration backup.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from mpp.core import RateLimiter, Route, SendPolicy
from mpp.core.error_policy import (
    ErrorClass,
    classify,
    is_terminal,
    may_retry,
    telegram_error,
)
from mpp.core.platforms_result import PublishResult
from tests.conftest import ingest, make_delivery


# --------------------------------------------------------------- error policy


def test_error_classification_core_codes():
    assert classify("FLOOD_WAIT") is ErrorClass.TEMPORARY
    assert classify("TELEGRAM_SERVER_ERROR") is ErrorClass.TEMPORARY
    assert classify("DESTINATION_INVALID") is ErrorClass.PERMANENT
    assert classify("BOT_REMOVED") is ErrorClass.PERMANENT
    assert classify("PERMISSION_DENIED") is ErrorClass.PERMANENT
    assert classify("ADAPTER_EXCEPTION") is ErrorClass.AMBIGUOUS
    assert classify("STALE_CLAIM") is ErrorClass.AMBIGUOUS


def test_retry_is_allowed_only_for_temporary_errors():
    assert may_retry("FLOOD_WAIT") is True
    assert may_retry("TELEGRAM_500") is True
    assert may_retry("DESTINATION_INVALID") is False
    assert may_retry("FORWARD_SOURCE_DELETED") is False
    assert may_retry("ADAPTER_EXCEPTION") is False


def test_terminal_codes():
    assert is_terminal("FORWARD_SOURCE_DELETED") is True
    assert is_terminal("SOURCE_MESSAGE_DELETED") is True
    assert is_terminal("DESTINATION_INVALID") is False


def test_telegram_description_mapping():
    assert telegram_error(400, "message to forward not found") == (
        "FORWARD_SOURCE_DELETED",
        "failed",
    )
    assert telegram_error(403, "bot is not a member of the group chat") == (
        "BOT_REMOVED",
        "needs_manager_review",
    )
    assert telegram_error(400, "chat not found") == (
        "DESTINATION_INVALID",
        "needs_manager_review",
    )
    assert telegram_error(400, "something unexpected") == (
        "INVALID_REQUEST",
        "needs_manager_review",
    )


# ------------------------------------------------------------------ pacing


def test_send_policy_is_clamped_to_safe_bounds():
    policy = SendPolicy(max_per_minute=500).normalized()
    assert policy.max_per_minute == 20
    assert SendPolicy(max_per_minute=0).normalized().max_per_minute == 1
    assert SendPolicy(max_per_minute=5).base_interval_seconds == 12.0


def test_rate_limiter_spaces_sends(app):
    now = [1000.0]
    limiter = RateLimiter(app.db, SendPolicy(max_per_minute=5), clock=lambda: now[0])
    assert limiter.delay_seconds() == 0.0

    limiter.record("published")
    now[0] += 2.0
    assert limiter.delay_seconds() == pytest.approx(10.0)
    now[0] += 10.0
    assert limiter.delay_seconds() == 0.0


def test_rate_limiter_flood_wait_raises_interval_and_persists(app):
    now = [2000.0]
    limiter = RateLimiter(app.db, SendPolicy(max_per_minute=5), clock=lambda: now[0])
    limiter.record("published")
    limiter.record("failed", "FLOOD_WAIT", retry_after=90)
    assert limiter.interval_seconds >= 90.0

    # A new process (new limiter object) must remember the penalty.
    reloaded = RateLimiter(app.db, SendPolicy(max_per_minute=5), clock=lambda: now[0])
    assert reloaded.interval_seconds >= 90.0
    assert reloaded.delay_seconds() >= 85.0


def test_rate_limiter_recovers_after_successes(app):
    now = [3000.0]
    limiter = RateLimiter(app.db, SendPolicy(max_per_minute=5), clock=lambda: now[0])
    limiter.record("published")
    limiter.record("failed", "FLOOD_WAIT", retry_after=60)
    raised = limiter.interval_seconds
    for _ in range(5):
        limiter.record("published")
    assert limiter.interval_seconds < raised


def test_rate_limiter_disabled_is_noop(app):
    limiter = RateLimiter(app.db, SendPolicy(max_per_minute=5), enabled=False)
    limiter.record("published")
    assert limiter.delay_seconds() == 0.0


def test_rate_limiter_long_idle_applies_resume_grace(app):
    now = [4000.0]
    limiter = RateLimiter(
        app.db,
        SendPolicy(max_per_minute=5, idle_reset_seconds=300, resume_grace_seconds=30),
        clock=lambda: now[0],
    )
    limiter.record("published")
    now[0] += 3600  # an hour offline
    assert limiter.delay_seconds() == pytest.approx(30.0)


# --------------------------------------------------------------- idempotency


def test_enqueue_is_idempotent_for_an_active_job(app, source_id):
    from mpp.database import Delivery, Destination

    with app.db.session() as session:
        destination = session.query(Destination).first()
        destination_id = destination.id

    message_id = ingest(app, source_id, suffix="idem-1").message_id
    first = app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])
    second = app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])

    assert second.job_id == first.job_id
    assert second.delivery_ids == first.delivery_ids
    assert second.created is False
    with app.db.session() as session:
        assert session.query(Delivery).count() == 1


def test_enqueue_adds_only_missing_destinations(app, source_id):
    from mpp.database import Account, Delivery, Destination

    with app.db.session() as session:
        account = session.query(Account).first()
        first_destination = session.query(Destination).first()
        second_destination = Destination(
            platform="mock",
            external_id="@mock-second",
            title="second",
            kind="group",
            assigned_account_id=account.id,
            enabled=True,
        )
        session.add(second_destination)
        session.commit()
        first_id = first_destination.id
        second_id = second_destination.id

    message_id = ingest(app, source_id, suffix="idem-2").message_id
    first = app.queue.enqueue(message_id, [Route(first_id, "channel_post")])
    second = app.queue.enqueue(
        message_id,
        [Route(first_id, "channel_post"), Route(second_id, "channel_post")],
    )
    assert second.job_id == first.job_id
    assert len(second.delivery_ids) == 2
    with app.db.session() as session:
        assert session.query(Delivery).count() == 2


# ------------------------------------------------------- permanent errors


class _FailedAdapter:
    enabled = True
    supports_forward = True

    def __init__(self, result: PublishResult) -> None:
        self.result = result
        self.calls = 0

    async def preflight(self, *args, **kwargs):
        from mpp.platforms.base import PreflightResult

        return PreflightResult(True)

    async def check_permission(self, external_id):
        return "permitted"

    async def forward(self, request):
        self.calls += 1
        return self.result

    async def send(self, request):
        self.calls += 1
        return self.result


def test_permanent_error_is_not_retried(app, source_id):
    from mpp.database import Delivery

    adapter = _FailedAdapter(
        PublishResult(
            status="failed",
            error_code="DESTINATION_INVALID",
            error_text="chat not found",
        )
    )
    app.adapters["mock"] = adapter
    claimed = make_delivery(app, source_id, suffix="perm-1")

    assert asyncio.run(app.delivery.process(claimed)) == "needs_manager_review"
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "needs_manager_review"
        assert row.error_class == "permanent"
        assert row.not_before is None
    assert adapter.calls == 1


def test_deleted_source_is_terminal_failure(app, source_id):
    from mpp.database import Delivery

    adapter = _FailedAdapter(
        PublishResult(
            status="failed",
            error_code="FORWARD_SOURCE_DELETED",
            error_text="message to forward not found",
        )
    )
    app.adapters["mock"] = adapter
    claimed = make_delivery(app, source_id, suffix="perm-2")

    assert asyncio.run(app.delivery.process(claimed)) == "failed"
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "failed"
        assert row.error_class == "permanent"


def test_temporary_error_still_retries(app, source_id):
    from mpp.database import Delivery

    adapter = _FailedAdapter(
        PublishResult(
            status="failed",
            error_code="TELEGRAM_SERVER_ERROR",
            error_text="502",
            retry_after=5,
        )
    )
    app.adapters["mock"] = adapter
    claimed = make_delivery(app, source_id, suffix="temp-1")

    assert asyncio.run(app.delivery.process(claimed)) == "pending"
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "pending"
        assert row.error_class == "temporary"
        assert row.not_before is not None


def test_attempt_history_keeps_error_class(app, source_id):
    from mpp.database import DeliveryAttempt

    adapter = _FailedAdapter(
        PublishResult(status="failed", error_code="BOT_REMOVED", error_text="kicked")
    )
    app.adapters["mock"] = adapter
    claimed = make_delivery(app, source_id, suffix="attempt-1")

    asyncio.run(app.delivery.process(claimed))
    with app.db.session() as session:
        attempt = (
            session.query(DeliveryAttempt)
            .filter(DeliveryAttempt.delivery_id == claimed.delivery_id)
            .one()
        )
        assert attempt.error_code == "BOT_REMOVED"
        assert attempt.error_class == "permanent"


# -------------------------------------------------------------- scheduler


def test_scheduler_waits_for_rate_limiter(app):
    class FakeLimiter:
        def __init__(self) -> None:
            self.delays = 0
            self.records = 0

        def delay_seconds(self) -> float:
            self.delays += 1
            return 0.02

        def record(self, *args, **kwargs) -> None:
            self.records += 1

    limiter = FakeLimiter()
    app.scheduler.rate_limiter = limiter
    app.delivery.rate_limiter = limiter
    app.seed_demo(count=1)

    started = time.monotonic()
    processed = asyncio.run(app.scheduler.run_once(force=True))
    elapsed = time.monotonic() - started

    assert processed == 1
    assert limiter.delays == 1
    assert limiter.records == 1
    assert elapsed >= 0.02


# --------------------------------------------------------------- migrations


def test_schema_has_error_class_and_queue_indexes(app):
    with app.db.engine.connect() as connection:
        delivery_columns = {
            row[1] for row in connection.execute(text("PRAGMA table_info(deliveries)"))
        }
        attempt_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(delivery_attempts)"))
        }
        indexes = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='index'")
            )
        }
        version = connection.execute(
            text("SELECT MAX(version) FROM schema_migrations")
        ).scalar()

    assert "error_class" in delivery_columns
    assert "error_class" in attempt_columns
    assert "ix_deliveries_status_not_before" in indexes
    assert "ix_jobs_message_status" in indexes
    assert int(version) >= 5


def test_initialize_is_idempotent(app):
    from mpp.database.migrations import initialize, pending_versions

    assert pending_versions(app.db.engine) == []
    initialize(app.db.engine)
    initialize(app.db.engine)
    assert pending_versions(app.db.engine) == []


def test_backup_before_migration_creates_a_copy(app):
    from mpp.database.migrations import backup_before_migration

    with app.db.engine.begin() as connection:
        connection.execute(text("DELETE FROM schema_migrations WHERE version = 5"))

    backup = backup_before_migration(app.db.engine)
    assert backup is not None
    path = Path(backup)
    assert path.exists() and path.stat().st_size > 0
    assert path.parent.name == "backups"


def test_rate_limiter_db_failure_never_allows_a_burst():
    """If the persisted clock cannot be read, assume a send just happened."""

    class BrokenDB:
        def session(self):
            raise RuntimeError("database is locked")

    limiter = RateLimiter(BrokenDB(), SendPolicy(max_per_minute=5))
    assert limiter.delay_seconds() >= 11.0


# ------------------------------------------------- live pacing integration


def _live_paced_app(tmp_path, *, max_per_minute: int = 20):
    """A real (non-mock-mode) App with no network access.

    Pacing is enabled exactly as in production; only the adapter is the local
    mock one, so no Telegram request is ever made.
    """
    from dataclasses import replace

    from mpp.app import App
    from mpp.database import Account, Destination, Source
    from tests.conftest import make_config

    base = make_config(tmp_path)
    config = replace(
        base,
        mock_mode=False,
        scheduler=replace(
            base.scheduler,
            max_sends_per_minute=max_per_minute,
            # Both batch sleeps are zero: any measured spacing can only come
            # from the rate limiter itself.
            batch_gap_seconds=0.0,
            inter_batch_gap_seconds=0.0,
            send_resume_grace_seconds=0.0,
        ),
        telegram=replace(base.telegram, require_vpn_isolation=False),
    )
    # Live mode now requires an explicit per-process confirmation as well as
    # the persisted first-run arm; this helper plays the operator who confirmed.
    application = App(config, configure_logs=False, live_confirmed=True)
    with application.db.session() as session:
        source = Source(
            platform="mock",
            external_id="mock-source-1",
            title="live-source",
            kind="channel",
            permission_status="permitted",
        )
        account = Account(
            platform="mock", label="mock-account", kind="bot", status="active"
        )
        session.add_all([source, account])
        session.flush()
        destination = Destination(
            platform="mock",
            external_id="@mock-channel",
            title="live-destination",
            kind="channel",
            assigned_account_id=account.id,
            enabled=True,
        )
        session.add(destination)
        session.commit()
        source_id, destination_id = source.id, destination.id

    # Satisfy the first-real-run gate without touching mock mode.
    application.state.set_first_run_armed(True)
    return application, source_id, destination_id


class _RecordingMockAdapter:
    """MockAdapter that timestamps each real send attempt."""

    platform = "mock"
    supports_forward = False

    def __init__(self) -> None:
        self.enabled = True
        self.sent_at: list[float] = []

    async def preflight(self, *args, **kwargs):
        from mpp.platforms.base import PreflightResult

        return PreflightResult(True)

    async def check_permission(self, external_id):
        return "permitted"

    async def send(self, request):
        self.sent_at.append(time.monotonic())
        return PublishResult(status="published", remote_id=f"live-{len(self.sent_at)}")

    async def forward(self, request):
        return await self.send(request)


def test_live_mode_enforces_real_spacing_between_sends(tmp_path):
    """End-to-end: two queued posts in non-mock mode must really be spaced."""
    from mpp.database import Delivery

    app, source_id, destination_id = _live_paced_app(tmp_path, max_per_minute=20)
    adapter = _RecordingMockAdapter()
    app.adapters["mock"] = adapter
    try:
        for index in range(2):
            message_id = ingest(app, source_id, suffix=f"pace-{index}").message_id
            app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])

        started = time.monotonic()
        assert asyncio.run(app.scheduler.run_once(force=True)) == 1
        first = time.monotonic()
        assert asyncio.run(app.scheduler.run_once(force=True)) == 1
        second = time.monotonic()

        assert len(adapter.sent_at) == 2, "both deliveries must actually be sent"
        assert first - started < 2.0, "the first send must not be delayed artificially"
        gap = second - first
        assert gap >= 2.9, f"20 sends/minute = 3s floor; measured {gap:.2f}s"
        assert gap < 10.0, f"pacing stalled instead of sending; measured {gap:.2f}s"

        with app.db.session() as session:
            statuses = {row.status for row in session.query(Delivery).all()}
        assert statuses == {"published"}

        # The last-send clock is persisted: a restarted process cannot burst.
        restarted = RateLimiter(app.db, SendPolicy(max_per_minute=20))
        assert restarted.delay_seconds() > 0
    finally:
        app.close()
