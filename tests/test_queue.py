from __future__ import annotations

from datetime import timedelta

from mpp.core import Route
from mpp.database import Destination, PublicationJob
from mpp.database.clock import utcnow
from tests.conftest import ingest


def _destination(app):
    with app.db.session() as session:
        destination = session.query(Destination).first()
        return destination.id, destination.assigned_account_id


def test_enqueue_and_claim(app, source_id):
    destination_id, account_id = _destination(app)
    message_id = ingest(app, source_id, suffix="q1").message_id

    enqueued = app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])
    assert len(enqueued.delivery_ids) == 1

    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    assert claimed.delivery_id == enqueued.delivery_ids[0]
    assert claimed.destination_platform == "mock"
    assert app.queue.claim_next(account_id) is None


def test_ttl_expiry_stops_pending_delivery(app, source_id):
    destination_id, _account_id = _destination(app)
    message_id = ingest(app, source_id, suffix="q2").message_id
    app.queue.enqueue(
        message_id, [Route(destination_id, "channel_post")],
        expires_at=utcnow() - timedelta(seconds=1),
    )
    assert app.queue.expire_due() == 1
    stats = app.queue.stats()
    assert stats["by_status"].get("stopped") == 1
    assert stats["active_jobs"] == 0


def test_finish_finalizes_job(app, source_id):
    destination_id, account_id = _destination(app)
    message_id = ingest(app, source_id, suffix="q3").message_id
    enqueued = app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])

    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    app.queue.finish(claimed.delivery_id, "published", remote_id="mock-1")

    with app.db.session() as session:
        job = session.get(PublicationJob, enqueued.job_id)
        assert job.status == "completed"


def test_release_claim_returns_delivery_without_spending_attempt(app, source_id):
    from mpp.database import Delivery

    destination_id, account_id = _destination(app)
    message_id = ingest(app, source_id, suffix="q4").message_id
    app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])

    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    app.queue.release_claim(claimed.delivery_id)

    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "pending"
        assert row.attempts == 0
    assert app.queue.claim_next(account_id) is not None


def test_reap_stale_claim_becomes_unknown_result(app, source_id):
    from mpp.database import Delivery

    destination_id, account_id = _destination(app)
    message_id = ingest(app, source_id, suffix="q5").message_id
    app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])

    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        row.updated_at = row.updated_at - timedelta(seconds=1200)
        session.commit()

    assert app.queue.reap_stale_claims(600) == 1
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "unknown_result"
        assert row.last_error_code == "STALE_CLAIM"
