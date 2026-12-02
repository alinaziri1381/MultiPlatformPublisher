from __future__ import annotations

import asyncio

from mpp.config import MockConfig
from mpp.platforms import MockAdapter
from tests.conftest import make_delivery


def test_successful_publish(app, source_id):
    claimed = make_delivery(app, source_id, suffix="d1")
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "published"
    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.status == "published"
        assert delivery.remote_id and delivery.remote_id.startswith("mock-")


def test_permission_denied_needs_review(app, source_id):
    claimed = make_delivery(
        app, source_id, suffix="d2", destination_external_id="@mock-channel:denied"
    )
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "needs_manager_review"
    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.last_error_code == "PERMISSION_DENIED"


def test_caption_too_long_needs_review(app, source_id):
    claimed = make_delivery(app, source_id, text="x" * 5000, suffix="d3")
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "needs_manager_review"
    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.last_error_code == "CAPTION_TOO_LONG"


def test_flood_wait_schedules_retry(app, source_id):
    app.adapters["mock"] = MockAdapter(MockConfig(latency_ms=0, flood_wait_after=1))
    claimed = make_delivery(app, source_id, suffix="d4")
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "pending"
    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.status == "pending"
        assert delivery.not_before is not None
        assert delivery.last_error_code == "FLOOD_WAIT"


def test_timeout_becomes_unknown_and_is_not_retried(app, source_id):
    app.adapters["mock"] = MockAdapter(MockConfig(latency_ms=0, failure_rate=1.0))
    claimed = make_delivery(app, source_id, suffix="d5")
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "unknown_result"

    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.status == "unknown_result"
        account_id = delivery.destination.assigned_account_id
    assert app.queue.claim_next(account_id) is None


def test_missing_adapter_needs_review(app, source_id):
    app.adapters.pop("mock", None)
    claimed = make_delivery(app, source_id, suffix="d6")
    status = asyncio.run(app.delivery.process(claimed))
    assert status == "needs_manager_review"
    with app.db.session() as session:
        from mpp.database import Delivery

        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.last_error_code == "ADAPTER_UNAVAILABLE"


def test_permission_check_is_cached(app, source_id, monkeypatch):
    from mpp.config import MockConfig
    from mpp.platforms import MockAdapter

    adapter = MockAdapter(MockConfig(latency_ms=0))
    calls = {"n": 0}
    original = adapter.check_permission

    async def counted(external_id):
        calls["n"] += 1
        return await original(external_id)

    monkeypatch.setattr(adapter, "check_permission", counted)
    app.adapters["mock"] = adapter

    first = make_delivery(app, source_id, suffix="cache1")
    assert asyncio.run(app.delivery.process(first)) == "published"
    second = make_delivery(app, source_id, suffix="cache2")
    assert asyncio.run(app.delivery.process(second)) == "published"
    assert calls["n"] == 1, "getChatMember must be cached between deliveries"


def test_kill_switch_blocks_send_without_spending_attempt(app, source_id):
    from mpp.database import Delivery

    app.delivery.kill_switch = lambda: False
    claimed = make_delivery(app, source_id, suffix="kill1")
    assert asyncio.run(app.delivery.process(claimed)) == "pending"
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "pending"
        assert row.attempts == 0
        assert row.not_before is not None
