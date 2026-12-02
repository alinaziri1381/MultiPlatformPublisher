"""Chaos test: failure injection must never lose or duplicate a delivery."""
from __future__ import annotations

import asyncio
from pathlib import Path


from mpp.core import IncomingMessage, Route
from mpp.core.platforms_result import PublishResult
from mpp.database import Account, Delivery, Destination
from mpp.database.clock import utcnow


def _enqueue(app, source_id: int, destination_id: int, suffix: str) -> int:
    result = app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id=f"chaos-{suffix}",
            date=utcnow(),
            text=f"chaos {suffix}",
            media=[],
            raw={"chaos": True},
        )
    )
    enqueued = app.queue.enqueue(result.message_id, [Route(destination_id, "channel_post")])
    return enqueued.delivery_ids[0]


def test_unknown_result_is_never_retried_automatically(app, source_id, monkeypatch):
    delivery_id = _enqueue(app, source_id, 1, "unknown")

    async def boom(request):
        raise RuntimeError("connection reset after the request was sent")

    monkeypatch.setattr(app.adapters["mock"], "send", boom)

    claimed = app.queue.claim_next(_account_of(app, delivery_id))
    assert claimed is not None
    assert asyncio.run(app.delivery.process(claimed)) == "unknown_result"

    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "unknown_result"
        assert row.attempts == 1
        assert row.last_error_code == "ADAPTER_EXCEPTION"

    for _ in range(5):
        assert app.queue.claim_next(_account_of(app, delivery_id)) is None
        assert asyncio.run(app.scheduler.run_once(force=True)) == 0

    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "unknown_result"
        assert row.attempts == 1, "unknown_result must not be blindly retried"


def test_flood_wait_pauses_only_that_account(app, source_id, monkeypatch):
    delivery_id = _enqueue(app, source_id, 1, "flood")
    account_id = _account_of(app, delivery_id)

    async def flood(request):
        return PublishResult(
            status="failed",
            error_code="FLOOD_WAIT",
            error_text="Too Many Requests: retry after 42",
            retry_after=42,
        )

    monkeypatch.setattr(app.adapters["mock"], "send", flood)
    claimed = app.queue.claim_next(account_id)
    assert asyncio.run(app.delivery.process(claimed)) == "pending"

    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "pending"
        assert row.last_error_code == "FLOOD_WAIT"
        assert row.not_before is not None

    paused = app.queue.paused_accounts()
    assert [p["account_id"] for p in paused] == [account_id]
    assert app.queue.claim_next(account_id) is None, "flooded account must stay paused"

    # A second, healthy account is unaffected by the first account's 429.
    with app.db.session() as session:
        healthy = Account(platform="mock", label="chaos-healthy", kind="bot")
        session.add(healthy)
        session.flush()
        destination = Destination(
            platform="mock", external_id="@chaos-healthy", title="chaos healthy",
            kind="channel", assigned_account_id=healthy.id, enabled=True,
        )
        session.add(destination)
        session.commit()
        healthy_account = healthy.id
        healthy_destination = destination.id

    _enqueue(app, source_id, healthy_destination, "healthy")
    assert app.queue.claim_next(healthy_account) is not None


def test_kill_switch_blocks_all_publishing(app, source_id, monkeypatch):
    delivery_id = _enqueue(app, source_id, 1, "kill")

    async def never(request):
        raise AssertionError("adapter must not be called while the kill switch is on")

    monkeypatch.setattr(app.adapters["mock"], "send", never)

    async def paused():
        app.scheduler.kill_switch = lambda: False  # "not safe to publish"
        return await app.scheduler.run_once(force=True)

    assert asyncio.run(paused()) == 0
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "pending"

    monkeypatch.undo()
    app.scheduler.kill_switch = lambda: True  # "safe to publish"
    assert asyncio.run(app.scheduler.run_once(force=True)) == 1
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "published"


def test_restart_recovery_moves_stale_publishing_to_review(app, source_id):
    delivery_id = _enqueue(app, source_id, 1, "recover")
    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        row.status = "publishing"
        session.commit()

    recovered = app.state.recover()
    assert recovered["publishing_to_unknown"] >= 1
    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "unknown_result", "interrupted sends must not be auto-resent"
        assert row.last_error_code == "INTERRUPTED_BY_RESTART"


def test_backup_restore_boots_in_global_stop(app, source_id, tmp_path: Path):
    delivery_id = _enqueue(app, source_id, 1, "backup")
    record = app.create_backup("manual")
    assert Path(record["path"]).exists()
    assert Path(record["path"]).suffix == ".enc"
    assert record["size_bytes"] > 0

    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        row.status = "publishing"
        session.commit()

    from mpp.app import restore_backup

    result = restore_backup(app.config, Path(record["path"]))
    assert result["global_stop"] is True
    assert result["queue"]["publishing"] == 0
    assert result["queue"]["needs_manager_review"] == 1

    fresh = app.__class__(app.config, configure_logs=False)
    try:
        assert fresh.state.is_global_stop() is True
        with fresh.db.session() as session:
            row = session.get(Delivery, delivery_id)
            assert row.status == "needs_manager_review"
            assert row.last_error_code == "RESTORE_REVIEW"
    finally:
        fresh.close()


def _account_of(app, delivery_id: int) -> int:
    with app.db.session() as session:
        delivery = session.get(Delivery, delivery_id)
        return session.get(Destination, delivery.destination_id).assigned_account_id
