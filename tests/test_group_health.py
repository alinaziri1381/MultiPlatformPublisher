from __future__ import annotations

import asyncio
from datetime import timedelta

from mpp.database import AuditLog, Delivery, Destination
from mpp.database.clock import utcnow
from mpp.monitoring import GroupHealthService, classify_error, recovery_state
from tests.conftest import make_delivery


def _actions(app) -> list[str]:
    with app.db.session() as session:
        return [row.action for row in session.query(AuditLog).all()]


def test_error_classification_uses_the_engine_taxonomy():
    assert classify_error("FLOOD_WAIT") == "temporary"
    assert classify_error("TELEGRAM_500") == "temporary"
    assert classify_error("PERMISSION_DENIED") == "permanent"
    assert classify_error("BOT_REMOVED") == "permanent"
    assert classify_error("ADAPTER_EXCEPTION") == "ambiguous"
    assert classify_error(None) == "temporary"
    assert recovery_state("unknown_result").startswith("نتیجهٔ نامشخص")


def test_group_health_reports_permanent_error_and_never_retries(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@broken-group", suffix="gh-1"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "needs_manager_review"
        delivery.last_error_code = "PERMISSION_DENIED"
        delivery.last_error_text = "bot is not a member of the chat"
        delivery.attempts = 1
        delivery.updated_at = utcnow()
        session.commit()

    rows = app.group_health()
    row = next(r for r in rows if r["external_id"] == "@@broken-group")
    assert row["status_key"] == "error_permanent"
    assert row["error_class"] == "permanent"
    assert row["error_class_fa"] == "دائمی"
    assert row["retry_pending"] is False
    assert row["permission_status"] == "denied"
    assert row["can_reactivate"] is False
    assert "ربات" in row["error_fa"]

    history = app.group_history(row["id"])
    assert history[0]["error_code"] == "PERMISSION_DENIED"
    assert history[0]["recovery"] == "منتظر تصمیم مدیر"


def test_temporary_error_is_marked_degraded_with_a_retry(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@slow-group", suffix="gh-2"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "pending"
        delivery.last_error_code = "FLOOD_WAIT"
        delivery.attempts = 2
        delivery.not_before = utcnow() + timedelta(seconds=30)
        delivery.updated_at = utcnow()
        session.commit()

    row = next(r for r in app.group_health() if r["external_id"] == "@@slow-group")
    assert row["status_key"] == "degraded"
    assert row["error_class"] == "temporary"
    assert row["retry_pending"] is True
    assert row["retry_at"] is not None


def test_reactivation_enables_group_keeps_error_memory_and_is_audited(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@revive-group", suffix="gh-3"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "failed"
        delivery.last_error_code = "BOT_REMOVED"
        delivery.attempts = 5
        session.commit()
        destination_id = delivery.destination_id
        app.toggle_destination(destination_id, False)

    row = next(r for r in app.group_health() if r["id"] == destination_id)
    assert row["status_key"] == "disabled"
    assert row["can_reactivate"] is True

    assert app.reactivate_destination(destination_id) is True
    with app.db.session() as session:
        assert session.get(Destination, destination_id).enabled is True
        delivery = session.get(Delivery, claimed.delivery_id)
        # Error memory is never erased by a reactivation.
        assert delivery.last_error_code == "BOT_REMOVED"
        assert delivery.status == "failed"
    assert "reactivate_destination" in _actions(app)
    # Idempotent: an already-enabled group is not re-activated twice.
    assert app.reactivate_destination(destination_id) is False


def test_error_feed_includes_customer_and_recovery_state(app, source_id):
    customer = app.customers.create_customer("cust-err", initial_credits=5)
    claimed = make_delivery(
        app, source_id, destination_external_id="@@cust-error-group", suffix="gh-4"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        destination = session.get(Destination, delivery.destination_id)
        destination.customer_id = customer["id"]
        delivery.status = "unknown_result"
        delivery.last_error_code = "ADAPTER_EXCEPTION"
        delivery.last_error_text = "TimeoutError: read timed out"
        delivery.updated_at = utcnow()
        delivery.created_at = utcnow()
        session.commit()

    feed = app.error_feed()
    row = next(item for item in feed if item["delivery_id"] == claimed.delivery_id)
    assert row["customer_code"] == "cust-err"
    assert row["error_class"] == "ambiguous"
    assert row["recovery"].startswith("نتیجهٔ نامشخص")
    assert row["retry_pending"] is False

    permanent_only = app.error_feed(class_key="permanent")
    assert all(item["error_class"] == "permanent" for item in permanent_only)


def test_monitoring_summary_and_diagnostics_shape(app):
    summary = app.monitoring_summary()
    assert set(summary) >= {
        "pending", "published", "failed", "review", "unknown",
        "temporary_errors", "permanent_errors", "destinations",
    }
    diag = app.diagnostics()
    assert diag["database"]["ok"] is True
    assert diag["mode"]["mock_mode"] is True
    assert "task_scheduler" in diag
    text = str(diag)
    assert "token_ciphertext" not in text
    assert "master.key" not in text.replace("master key", "")


def test_health_service_is_read_only_for_deliveries(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@readonly-group", suffix="gh-5"
    )
    asyncio.run(app.delivery.process(claimed))
    service = GroupHealthService(app.db, app.state)
    before = [(d.id, d.status) for d in _all_deliveries(app)]
    service.rows()
    service.summary()
    service.error_feed()
    service.group_history(claimed.destination_id)
    assert before == [(d.id, d.status) for d in _all_deliveries(app)]


def _all_deliveries(app):
    with app.db.session() as session:
        return session.query(Delivery).order_by(Delivery.id).all()
