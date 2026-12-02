"""Load test: 90 deliveries across 3 accounts must drain without losing work.

The production rate limits (15s per send, 60s per batch) are the bottleneck in
real life, so this test drives the scheduler with zero gaps to measure the
engine itself: claim concurrency, per-account serialisation, DB integrity and
metric accuracy under a burst.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from mpp.config import SchedulerConfig
from mpp.core import IncomingMedia, IncomingMessage, Route
from mpp.database import Account, Delivery, Destination
from mpp.database.clock import utcnow

ACCOUNTS = 3
DESTINATIONS_PER_ACCOUNT = 2
MESSAGES = 25


def _png(index: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + bytes([index % 251]) * 64


@pytest.fixture
def load_app(config, tmp_path):
    import dataclasses

    config = dataclasses.replace(
        config,
        scheduler=SchedulerConfig(
            batch_size=8, batch_gap_seconds=0.0, inter_batch_gap_seconds=0.0,
            poll_interval_seconds=0.0, max_concurrent_accounts=ACCOUNTS,
        ),
        mock=dataclasses.replace(config.mock, latency_ms=0),
    )
    from mpp.app import App

    app = App(config, configure_logs=False)
    app.init_defaults()
    with app.db.session() as session:
        for account_index in range(ACCOUNTS):
            account = Account(platform="mock", label=f"load-{account_index}", kind="bot")
            session.add(account)
            session.flush()
            for dest_index in range(DESTINATIONS_PER_ACCOUNT):
                session.add(
                    Destination(
                        platform="mock",
                        external_id=f"@load-{account_index}-{dest_index}",
                        title=f"load {account_index}/{dest_index}",
                        kind="channel",
                        assigned_account_id=account.id,
                        enabled=True,
                    )
                )
        session.commit()
    yield app
    app.close()


def test_burst_of_90_deliveries_drains_cleanly(load_app):
    app = load_app
    with app.db.session() as session:
        session.query(Account).first()
    from mpp.database import Source

    with app.db.session() as session:
        source_id = session.query(Source).filter(Source.platform == "mock").first().id
        destinations = [
            destination.id for destination in session.query(Destination).all()
        ]

    run_id = app.create_run()
    for index in range(MESSAGES):
        media = (
            [IncomingMedia(_png(index), f"load-{index}.png", "image/png", 1200, 800)]
            if index % 2 else []
        )
        result = app.content.ingest(
            IncomingMessage(
                source_id=source_id,
                source_message_id=f"load-{index}",
                date=utcnow(),
                text=f"load message {index}",
                media=media,
                raw={"load": True},
            )
        )
        routes = [Route(dest_id, "channel_post") for dest_id in destinations]
        app.queue.enqueue(result.message_id, routes, run_id=run_id)

    total = MESSAGES * len(destinations)
    started = time.monotonic()
    processed = 0
    for _ in range(total * 2):
        processed += asyncio.run(app.scheduler.run_once(force=True))
        backlog = app.queue.stats()["pending"]
        if backlog == 0:
            break
    elapsed = time.monotonic() - started

    stats = app.queue.stats()
    assert processed == total, stats
    assert stats["pending"] == 0
    assert stats["publishing"] == 0
    assert stats["by_status"] == {"published": total}

    with app.db.session() as session:
        for delivery in session.query(Delivery).all():
            assert delivery.status == "published"
            assert delivery.attempts == 1
            assert delivery.remote_id

    snapshot = app.metrics.snapshot(1)
    assert snapshot["delivery_published"] == total
    assert snapshot["delivery_attempts"] == total
    assert snapshot["job_enqueued"] == MESSAGES
    assert snapshot["delivery_enqueued"] == total

    print(f"\nload: {total} deliveries in {elapsed:.2f}s "
          f"({total / max(elapsed, 1e-6):.0f} deliveries/s)")
    assert elapsed < 60


def test_scheduler_reports_paused_accounts(load_app):
    app = load_app
    with app.db.session() as session:
        destination = session.query(Destination).first()
        account_id = destination.assigned_account_id

    assert app.queue.pause_account(destination.id, 120) == account_id
    paused = app.queue.paused_accounts()
    assert paused and paused[0]["account_id"] == account_id
    assert 0 < paused[0]["paused_for_seconds"] <= 120
    assert app.queue.account_ids_with_work().count(account_id) == 0
    assert app.queue.claim_next(account_id) is None
