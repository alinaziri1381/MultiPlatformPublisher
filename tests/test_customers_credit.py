from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from mpp.app import App
from mpp.database import AuditLog, Customer, Destination
from mpp.database.clock import utcnow
from tests.conftest import make_delivery


def _link(app, customer_id: int, external_id: str = "@credit-group") -> int:
    from mpp.database import Account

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


def _audit_actions(app) -> list[str]:
    with app.db.session() as session:
        return [row.action for row in session.query(AuditLog).all()]


def test_create_customer_records_credit_transaction_and_audit(app):
    row = app.customers.create_customer(
        "cust-a", display_name="مشتری الف", initial_credits=3, quota_limit=10
    )
    assert row["balance"] == 3
    assert row["status"] == "active"
    transactions = app.customers.transactions(row["id"])
    assert len(transactions) == 1
    assert transactions[0]["kind"] == "credit"
    assert transactions[0]["amount"] == 3
    assert transactions[0]["balance_after"] == 3
    assert "create_customer" in _audit_actions(app)

    with pytest.raises(ValueError):
        app.customers.create_customer("cust-a")
    with pytest.raises(ValueError):
        app.customers.create_customer("   ")


def test_published_delivery_debits_exactly_one_credit(app, source_id):
    customer = app.customers.create_customer("cust-b", initial_credits=3)
    _link(app, customer["id"])

    claimed = make_delivery(
        app, source_id, destination_external_id="@credit-group", suffix="charge-1"
    )
    assert asyncio.run(app.delivery.process(claimed)) == "published"

    detail = app.customers.get_customer(customer["id"])
    assert detail["balance"] == 2
    assert detail["quota_used"] == 1
    assert detail["published"] == 1
    debits = [
        tx for tx in app.customers.transactions(customer["id"]) if tx["kind"] == "debit"
    ]
    assert len(debits) == 1
    assert debits[0]["delivery_id"] == claimed.delivery_id
    assert debits[0]["amount"] == -1

    # Same delivery charged again: never a second deduction.
    repeat = app.customers.charge_delivery(claimed.delivery_id, claimed.destination_id)
    assert repeat == {
        "charged": False,
        "duplicate": True,
        "customer_id": customer["id"],
        "balance": 2,
        "transaction_id": debits[0]["id"],
    }
    assert app.customers.get_customer(customer["id"])["balance"] == 2


def test_destination_without_customer_is_not_charged(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@free-group", suffix="free-1"
    )
    assert asyncio.run(app.delivery.process(claimed)) == "published"
    assert app.customers.charge_delivery(claimed.delivery_id, claimed.destination_id) is None


def test_balance_and_ledger_survive_restart(config, app, source_id):
    customer = app.customers.create_customer("cust-c", initial_credits=2)
    _link(app, customer["id"])
    claimed = make_delivery(
        app, source_id, destination_external_id="@credit-group", suffix="restart-1"
    )
    asyncio.run(app.delivery.process(claimed))

    reopened = App(config, configure_logs=False)
    try:
        detail = reopened.customers.get_customer(customer["id"])
        assert detail["balance"] == 1
        debits = [
            tx for tx in reopened.customers.transactions(customer["id"])
            if tx["kind"] == "debit"
        ]
        assert len(debits) == 1
        # A second publish hook after restart still cannot double-charge.
        again = reopened.customers.charge_delivery(claimed.delivery_id, claimed.destination_id)
        assert again["duplicate"] is True
        assert reopened.customers.get_customer(customer["id"])["balance"] == 1
    finally:
        reopened.close()


def test_add_credits_and_quota_management_are_audited(app):
    customer = app.customers.create_customer("cust-d", initial_credits=0)
    result = app.customers.add_credits(customer["id"], 25, note="شارژ دستی")
    assert result["balance"] == 25

    with pytest.raises(ValueError):
        app.customers.add_credits(customer["id"], 0)
    with pytest.raises(ValueError):
        app.customers.set_quota(customer["id"], -1)

    app.customers.set_quota(customer["id"], 5, period_days=7)
    detail = app.customers.get_customer(customer["id"])
    assert detail["quota_limit"] == 5
    assert detail["period_days"] == 7

    actions = _audit_actions(app)
    assert "credit_change" in actions
    assert "set_quota" in actions


def test_quota_period_rolls_over_before_charging(app):
    customer = app.customers.create_customer(
        "cust-e", initial_credits=5, quota_limit=1, period_days=30
    )
    _link(app, customer["id"])
    with app.db.session() as session:
        row = session.get(Customer, customer["id"])
        row.quota_used = 1
        row.period_start = utcnow() - timedelta(days=31)
        session.commit()

    # The maintenance loop rolls expired periods before the queue claims, so an
    # exhausted quota from the previous period never blocks the new one.
    assert app.customers.run_period_maintenance()["rolled"] == 1
    claimed = make_delivery(
        app, source_id_from_fixture(app), destination_external_id="@credit-group",
        suffix="rollover-1",
    )
    asyncio.run(app.delivery.process(claimed))
    detail = app.customers.get_customer(customer["id"])
    assert detail["quota_used"] == 1  # reset then charged once in the new period


def source_id_from_fixture(app) -> int:
    from mpp.database import Source

    with app.db.session() as session:
        return int(session.query(Source).filter(Source.platform == "mock").first().id)


def test_suspending_customer_disables_their_groups_and_is_audited(app):
    customer = app.customers.create_customer("cust-f", initial_credits=1)
    destination_id = _link(app, customer["id"])

    result = app.customers.suspend(customer["id"])
    assert result["changed"] is True
    assert destination_id in result["disabled_destinations"]
    with app.db.session() as session:
        assert session.get(Destination, destination_id).enabled is False
    assert app.customers.get_customer(customer["id"])["status"] == "suspended"
    assert "suspend_customer" in _audit_actions(app)

    # Reactivation does not silently re-enable groups.
    app.customers.activate(customer["id"])
    with app.db.session() as session:
        assert session.get(Destination, destination_id).enabled is False
    assert "activate_customer" in _audit_actions(app)


def test_notice_text_and_pending_notice_queue(app):
    customer = app.customers.create_customer("cust-g", initial_credits=4)
    _link(app, customer["id"])
    claimed = make_delivery(
        app, source_id_from_fixture(app), destination_external_id="@credit-group",
        suffix="notice-1",
    )
    asyncio.run(app.delivery.process(claimed))

    notice = app.customers.remaining_notice(customer["id"])
    assert "اعتبار باقیمانده شما برای فوروارد: 3" in notice

    pending = app.customers.pending_notices()
    assert any(item["customer_id"] == customer["id"] for item in pending)
    # Mock mode never touches the network and never marks a notice as sent.
    assert app.flush_credit_notices() == {"sent": 0, "failed": 0, "skipped": 0}
    assert app.customers.pending_notices()
