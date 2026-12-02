"""Product rules the owner asked for, pinned by tests.

* A customer's groups are not sent to while the customer has no credit or an
  exhausted quota; the work stays queued and resumes on top-up.
* The customer is reminded at 10 credits left and every day in the last 10 days
  of the period.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from mpp.core import Route
from mpp.database import (
    Account,
    AuditLog,
    CreditTransaction,
    Customer,
    Delivery,
    Destination,
)
from mpp.database.clock import utcnow
from tests.conftest import ingest, make_delivery


def _link(app, customer_id: int, external_id: str) -> int:
    with app.db.session() as session:
        destination = (
            session.query(Destination)
            .filter(Destination.external_id == external_id)
            .first()
        )
        if destination is None:
            account = session.query(Account).filter(Account.platform == "mock").first()
            destination = Destination(
                platform="mock",
                external_id=external_id,
                title=external_id,
                kind="group",
                assigned_account_id=account.id,
                enabled=True,
            )
            session.add(destination)
            session.commit()
        destination_id = int(destination.id)
    app.customers.link_destination(destination_id, customer_id)
    return destination_id


def _queue_pending(app, source_id: int, destination_id: int, suffix: str) -> int:
    result = ingest(app, source_id, text=f"متن {suffix}", suffix=suffix)
    app.queue.enqueue(result.message_id, [Route(destination_id, "channel_post")])
    with app.db.session() as session:
        delivery = (
            session.query(Delivery)
            .filter(Delivery.destination_id == destination_id, Delivery.status == "pending")
            .order_by(Delivery.id.desc())
            .first()
        )
        return int(delivery.id)


def _account_id(app, destination_id: int) -> int:
    with app.db.session() as session:
        return int(session.get(Destination, destination_id).assigned_account_id)


def _actions(app) -> list[str]:
    with app.db.session() as session:
        return [row.action for row in session.query(AuditLog).all()]


def _publish_first(app, source_id: int, external_id: str, suffix: str) -> None:
    claimed = make_delivery(
        app, source_id, text="اول", destination_external_id=external_id, suffix=suffix
    )
    assert asyncio.run(app.delivery.process(claimed)) == "published"


def test_exhausted_credit_stops_the_groups_and_a_top_up_resumes_them(app, source_id):
    customer = app.customers.create_customer("gate-credit", initial_credits=1)
    destination_id = _link(app, customer["id"], "@gate-credit")
    _publish_first(app, source_id, "@gate-credit", "gate-credit-1")

    assert app.customers.get_customer(customer["id"])["balance"] == 0
    assert "customer_service_blocked" in _actions(app)

    pending_id = _queue_pending(app, source_id, destination_id, "gate-credit-2")
    account_id = _account_id(app, destination_id)
    assert app.queue.claim_next(account_id) is None
    assert account_id not in app.queue.account_ids_with_work()
    with app.db.session() as session:
        assert session.get(Delivery, pending_id).status == "pending"

    row = next(r for r in app.group_health() if r["id"] == destination_id)
    assert row["status_key"] == "blocked"
    assert row["status_fa"] == "توقف سرویس"
    assert row["blocked_reason"] == "credit"
    assert app.customers.blocked_destinations() == 1
    assert app.monitoring_summary()["blocked_destinations"] == 1
    assert "CUSTOMER_SERVICE_BLOCKED" in [a["code"] for a in app.check_alerts()]

    app.customers.add_credits(customer["id"], 5, note="شارژ مجدد")
    assert "customer_service_resumed" in _actions(app)
    claimed = app.queue.claim_next(account_id)
    assert claimed is not None and claimed.delivery_id == pending_id
    assert app.customers.get_customer(customer["id"])["blocked"] is False


def test_exhausted_quota_stops_until_the_owner_raises_it(app, source_id):
    customer = app.customers.create_customer(
        "gate-quota", initial_credits=10, quota_limit=1
    )
    destination_id = _link(app, customer["id"], "@gate-quota")
    _publish_first(app, source_id, "@gate-quota", "gate-quota-1")

    detail = app.customers.get_customer(customer["id"])
    assert detail["quota_exhausted"] is True
    assert detail["blocked_reason"] == "quota"

    _queue_pending(app, source_id, destination_id, "gate-quota-2")
    account_id = _account_id(app, destination_id)
    assert app.queue.claim_next(account_id) is None

    app.customers.set_quota(customer["id"], 5)
    assert "customer_service_resumed" in _actions(app)
    assert app.queue.claim_next(account_id) is not None


def test_expired_period_rolls_and_unblocks_without_owner_action(app, source_id):
    customer = app.customers.create_customer(
        "gate-period", initial_credits=10, quota_limit=1
    )
    destination_id = _link(app, customer["id"], "@gate-period")
    with app.db.session() as session:
        row = session.get(Customer, customer["id"])
        row.quota_used = 1
        row.period_start = utcnow() - timedelta(days=45)
        session.commit()

    _queue_pending(app, source_id, destination_id, "gate-period-1")
    account_id = _account_id(app, destination_id)
    assert app.queue.claim_next(account_id) is None

    assert app.customers.run_period_maintenance()["rolled"] == 1
    assert app.customers.get_customer(customer["id"])["quota_used"] == 0
    assert app.queue.claim_next(account_id) is not None


def test_notice_text_covers_low_credit_empty_account_and_period_end(app):
    low = app.customers.create_customer("low", initial_credits=10)
    text = app.customers.remaining_notice(low["id"])
    assert "فقط 10 اعتبار باقی مانده است" in text
    assert "روز" not in text

    empty = app.customers.create_customer("empty", initial_credits=0)
    assert "اعتبار/سهمیهٔ شما تمام شده است" in app.customers.remaining_notice(empty["id"])

    ending = app.customers.create_customer(
        "ending", initial_credits=100, period_days=9
    )
    ending_text = app.customers.remaining_notice(ending["id"])
    assert "فقط 9 روز تا پایان دورهٔ اشتراک" in ending_text
    assert app.customers.days_left_from(ending["id"]) == 9


def test_daily_reminder_is_queued_once_per_day_in_the_last_ten_days(app):
    customer = app.customers.create_customer(
        "reminder", initial_credits=100, period_days=9
    )
    assert app.customers.run_period_maintenance()["reminders"] == 1
    assert app.customers.run_period_maintenance()["reminders"] == 0  # same day: no duplicate
    assert "credit_reminder" in _actions(app)

    with app.db.session() as session:
        kinds = [
            tx.kind
            for tx in session.query(CreditTransaction)
            .filter(CreditTransaction.customer_id == customer["id"])
            .order_by(CreditTransaction.id)
        ]
    assert kinds == ["credit", "notice"]
    notices = [n for n in app.customers.pending_notices() if n["customer_code"] == "reminder"]
    assert any("فقط 9 روز" in notice["text"] for notice in notices)

    far = app.customers.create_customer("far", initial_credits=100, period_days=30)
    assert app.customers.run_period_maintenance()["reminders"] == 0
    with app.db.session() as session:
        assert session.get(Customer, far["id"]).last_reminder_date is None
        assert session.get(Customer, customer["id"]).last_reminder_date is not None


def test_blocked_customer_gets_no_period_reminder(app):
    app.customers.create_customer("blocked-reminder", initial_credits=0, period_days=9)
    assert app.customers.run_period_maintenance()["reminders"] == 0


def test_python_rule_and_queue_sql_are_one_definition(app):
    """The UI verdict and the engine SQL come from mpp/customers/gate.py."""
    from sqlalchemy import text

    from mpp.customers.gate import blocked_reason as python_reason
    from mpp.customers.gate import gate_sql

    cases = {
        "gate-ok": (5, 0, 0, "active"),
        "gate-no-credit": (0, 0, 0, "active"),
        "gate-full-quota": (5, 3, 3, "active"),
        "gate-off": (5, 0, 0, "suspended"),
    }
    destinations: dict[str, int] = {}
    for code, (balance, used, limit, status) in cases.items():
        customer = app.customers.create_customer(
            code, initial_credits=balance, quota_limit=limit
        )
        destinations[code] = _link(app, customer["id"], f"@{code}")
        with app.db.session() as session:
            row = session.get(Customer, customer["id"])
            row.status = status
            row.quota_used = used
            session.commit()

    with app.db.session() as session:
        sql_verdict = dict(
            session.execute(
                text(f"SELECT de.id, {gate_sql('de.customer_id')} FROM destinations de")
            ).all()
        )
        customers = {c.code: c for c in session.query(Customer).all()}

    for code, destination_id in destinations.items():
        reason = python_reason(customers[code])
        assert bool(sql_verdict[destination_id]) is (reason is None), code


def test_dashboard_health_flags_blocked_groups(app):
    from mpp.admin import viewmodels as vm

    customer = app.customers.create_customer("gate-health", initial_credits=0)
    destination_id = _link(app, customer["id"], "@gate-health")
    health = vm.system_health(app.status(), app.monitoring_summary())
    assert health["key"] == "attention"
    assert any("اعتبار/سهمیه" in reason for reason in health["reasons"])
    assert [row["id"] for row in vm.groups(app, status_key="blocked")] == [destination_id]
