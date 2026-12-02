"""Regression tests for the P0/P1 hardening pass.

Covers: live-send confirmation, schema v4 -> v7 upgrade, review re-check,
pre-send customer gate, conservative pruning and secret redaction.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import pytest
from sqlalchemy import text

from mpp.core import Route
from mpp.core.platforms_result import PublishResult
from mpp.database.clock import utcnow
from tests.conftest import ingest, make_delivery

# ---------------------------------------------------------------- migration


def test_v4_database_upgrades_to_current_schema_idempotently(tmp_path):
    """A v4 database (the live shape) must reach v7 and stay there."""
    from mpp.database import Database
    from mpp.database.migrations import (
        SCHEMA_VERSION,
        initialize,
        pending_versions,
    )

    database = Database(f"sqlite:///{(tmp_path / 'v4.db').as_posix()}")

    # Build the pre-migration (v4) shape by hand: the four tables that the 5/6/7
    # migrations alter, exactly as they looked before those columns existed.
    with database.engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE deliveries (id INTEGER PRIMARY KEY, job_id INTEGER, "
            "destination_id INTEGER, operation_type VARCHAR(16), "
            "status VARCHAR(24), attempts INTEGER DEFAULT 0, "
            "last_error_code VARCHAR(64), last_error_text TEXT, "
            "remote_id VARCHAR(256), not_before DATETIME, "
            "created_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text(
            "CREATE TABLE delivery_attempts (id INTEGER PRIMARY KEY, "
            "delivery_id INTEGER, attempt_no INTEGER DEFAULT 1, "
            "started_at DATETIME, finished_at DATETIME, "
            "outcome VARCHAR(24), error_code VARCHAR(64), error_text TEXT, "
            "remote_id VARCHAR(256))"
        ))
        conn.execute(text(
            "CREATE TABLE destinations (id INTEGER PRIMARY KEY, "
            "platform VARCHAR(32), external_id VARCHAR(256), "
            "title VARCHAR(512), kind VARCHAR(32), "
            "assigned_account_id INTEGER, accepted_source_ids_json TEXT, "
            "story_enabled BOOLEAN, enabled BOOLEAN, created_at DATETIME)"
        ))
        conn.execute(text(
            "CREATE TABLE publication_jobs (id INTEGER PRIMARY KEY, "
            "message_id INTEGER, run_id INTEGER, status VARCHAR(16), "
            "priority INTEGER, created_at DATETIME, expires_at DATETIME, "
            "started_at DATETIME, finished_at DATETIME, cancel_reason TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, "
            "name VARCHAR(128) NOT NULL, applied_at DATETIME NOT NULL)"
        ))
        for version, name in ((1, "initial"), (2, "account_flood_until"),
                              (3, "source_collector_account"),
                              (4, "telegram_updates_inbox")):
            conn.execute(
                text(
                    "INSERT INTO schema_migrations (version, name, applied_at) "
                    "VALUES (:v, :n, CURRENT_TIMESTAMP)"
                ),
                {"v": version, "n": name},
            )

    assert pending_versions(database.engine) == list(range(5, SCHEMA_VERSION + 1))

    initialize(database.engine)
    initialize(database.engine)  # idempotent: no duplicate-column error
    assert pending_versions(database.engine) == []

    with database.engine.connect() as conn:
        version = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).scalar()
        delivery_columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(deliveries)"))
        }
        attempt_columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(delivery_attempts)"))
        }
        destination_columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(destinations)"))
        }
        customer_columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info(customers)"))
        }
        customer_tables_ok = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' "
                     "AND name IN ('customers','credit_transactions')")
            )
        }
        indexes = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='index'")
            )
        }
        quick_check = conn.execute(text("PRAGMA quick_check")).scalar()
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
        }

    assert int(version) == SCHEMA_VERSION
    assert "error_class" in delivery_columns
    assert "error_class" in attempt_columns
    assert "customer_id" in destination_columns
    assert "last_reminder_date" in customer_columns
    assert {"plan_code", "group_limit", "daily_limit", "daily_used",
            "daily_reset_on"} <= customer_columns
    assert "subscription_plans" in tables
    assert {"ix_deliveries_status_not_before", "ix_jobs_message_status",
            "ix_destinations_customer_id"} <= indexes
    assert customer_tables_ok == {"customers", "credit_transactions"}
    assert quick_check == "ok"
    database.dispose()


def test_doctor_reports_schema_and_quick_check(app):
    from mpp.database.migrations import SCHEMA_VERSION

    report = app.doctor()
    assert report["schema"]["code_version"] == SCHEMA_VERSION
    assert report["schema"]["pending_versions"] == []
    assert report["schema"]["recorded_version"] == SCHEMA_VERSION
    assert report["quick_check"] == "ok"
    assert "mode=" in report["mode"]
    assert report["windows_tasks"]["registered_by_app"] is False


# ------------------------------------------------------- live send gate


def test_live_mode_without_confirmation_never_sends(app, source_id):
    """mock_mode=False + armed + no runtime confirmation = zero sends."""
    from dataclasses import replace

    app.config = replace(app.config, mock_mode=False)
    app.state.set_first_run_armed(True)
    app.live_confirmed = False

    claimed = make_delivery(app, source_id, suffix="gate-live-0")
    app.queue.finish(claimed.delivery_id, "pending")
    assert asyncio.run(app.scheduler.run_tick()) == 0
    assert app._publish_allowed() is False
    assert "sends=BLOCKED" in app.mode_banner()

    app.live_confirmed = True
    assert app._publish_allowed() is True
    assert asyncio.run(app.scheduler.run_tick()) == 1


# ------------------------------------------------------- review re-check


class _VerdictAdapter:
    enabled = True
    supports_forward = False

    def __init__(self, verdict: str = "denied") -> None:
        self.verdict = verdict
        self.checks: list[str] = []
        self.sends = 0

    async def preflight(self, *args, **kwargs):
        from mpp.platforms.base import PreflightResult

        return PreflightResult(True)

    async def check_permission(self, external_id):
        self.checks.append(external_id)
        return self.verdict

    async def send(self, request):
        self.sends += 1
        return PublishResult(status="published", remote_id="x")

    async def forward(self, request):
        return await self.send(request)


def _park(app, source_id, external_id: str, code: str, suffix: str) -> int:
    claimed = make_delivery(
        app, source_id, destination_external_id=external_id, suffix=suffix
    )
    app.queue.finish(
        claimed.delivery_id, "needs_manager_review", error_code=code,
        error_class="permanent",
    )
    return claimed.delivery_id


def _actions(app) -> list[str]:
    from mpp.database import AuditLog

    with app.db.session() as session:
        return [row.action for row in session.query(AuditLog).all()]


def test_recheck_keeps_a_denied_destination_parked(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("denied")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-denied", "BOT_NOT_MEMBER", "rc-1")

    report = asyncio.run(app.recheck_review_deliveries(limit=100))

    assert report["destinations_checked"] == 1
    assert report["requeued"] == 0
    assert adapter.checks == ["@rc-denied"]
    assert adapter.sends == 0
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "needs_manager_review"


def test_recheck_requeues_a_now_permitted_destination_with_audit(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    first = _park(app, source_id, "@rc-ok", "BOT_NOT_MEMBER", "rc-2")
    second = _park(app, source_id, "@rc-ok", "BOT_NOT_MEMBER", "rc-3")

    report = asyncio.run(app.recheck_review_deliveries(limit=100))

    assert report["requeued"] == 2
    assert adapter.checks == ["@rc-ok"], "one call per destination, not per delivery"
    with app.db.session() as session:
        for delivery_id in (first, second):
            row = session.get(Delivery, delivery_id)
            assert row.status == "pending"
            assert row.not_before is None
            assert row.last_error_code is None
    assert "recheck_review" in _actions(app)


def test_recheck_never_touches_terminal_or_foreign_errors(app, source_id):
    from mpp.database import Delivery, Destination

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    deleted = _park(app, source_id, "@rc-src", "FORWARD_SOURCE_DELETED", "rc-4")
    blocked = _park(app, source_id, "@rc-cust", "CUSTOMER_NO_BALANCE", "rc-5")
    disabled = _park(app, source_id, "@rc-off", "BOT_NOT_MEMBER", "rc-6")
    with app.db.session() as session:
        destination = (
            session.query(Destination)
            .filter(Destination.external_id == "@rc-off")
            .one()
        )
        destination.enabled = False
        session.commit()

    report = asyncio.run(app.recheck_review_deliveries(limit=100))

    assert report["destinations_checked"] == 0
    assert adapter.checks == []
    with app.db.session() as session:
        for delivery_id in (deleted, blocked, disabled):
            assert session.get(Delivery, delivery_id).status == "needs_manager_review"


def test_recheck_dry_run_changes_nothing(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-dry", "PERMISSION_DENIED", "rc-7")

    report = asyncio.run(app.recheck_review_deliveries(limit=100, dry_run=True))

    assert report["permitted"] == 1
    assert report["requeued"] == 0
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "needs_manager_review"


def test_recheck_archives_stale_rows_and_requeues_fresh_ones(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    stale = _park(app, source_id, "@rc-age", "BOT_NOT_MEMBER", "rc-8")
    fresh = _park(app, source_id, "@rc-age", "BOT_NOT_MEMBER", "rc-9")
    with app.db.session() as session:
        session.get(Delivery, stale).created_at = utcnow() - timedelta(hours=48)
        session.commit()

    report = asyncio.run(
        app.recheck_review_deliveries(limit=100, max_age_hours=24)
    )

    assert report["max_age_hours"] == 24
    assert report["expired"] == 1
    assert report["requeued"] == 1
    assert adapter.checks == ["@rc-age"]
    with app.db.session() as session:
        assert session.get(Delivery, stale).status == "expired_in_review"
        assert session.get(Delivery, fresh).status == "pending"
    assert "recheck_review_expired" in _actions(app)


def test_recheck_stale_only_makes_no_network_call(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-old", "BOT_NOT_MEMBER", "rc-10")
    with app.db.session() as session:
        session.get(Delivery, delivery_id).created_at = utcnow() - timedelta(hours=72)
        session.commit()

    report = asyncio.run(
        app.recheck_review_deliveries(limit=100, max_age_hours=24)
    )

    assert report["destinations_checked"] == 0
    assert report["expired"] == 1
    assert adapter.checks == []
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "expired_in_review"


def test_recheck_retry_cap_archives_a_permanently_denied_row(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("denied")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-cap", "BOT_NOT_MEMBER", "rc-12")

    report = asyncio.run(
        app.recheck_review_deliveries(limit=100, retry_cap=1)
    )

    assert report["capped"] == 1
    assert adapter.checks == ["@rc-cap"]
    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "expired_in_review"
        assert row.review_retries == 1
    assert "recheck_review_retry_cap" in _actions(app)


def test_recheck_permitted_resets_the_retry_counter(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-reset", "BOT_NOT_MEMBER", "rc-13")
    with app.db.session() as session:
        session.get(Delivery, delivery_id).review_retries = 2
        session.commit()

    report = asyncio.run(
        app.recheck_review_deliveries(limit=100, retry_cap=3)
    )
    assert report["requeued"] == 1
    with app.db.session() as session:
        row = session.get(Delivery, delivery_id)
        assert row.status == "pending"
        assert row.review_retries == 0


def test_recheck_stale_dry_run_reports_without_archiving(app, source_id):
    from mpp.database import Delivery

    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    delivery_id = _park(app, source_id, "@rc-old-dry", "PERMISSION_DENIED", "rc-11")
    with app.db.session() as session:
        session.get(Delivery, delivery_id).created_at = utcnow() - timedelta(hours=48)
        session.commit()

    report = asyncio.run(
        app.recheck_review_deliveries(
            limit=100, dry_run=True, max_age_hours=24
        )
    )

    assert report["expired"] == 1
    assert report["requeued"] == 0
    with app.db.session() as session:
        assert session.get(Delivery, delivery_id).status == "needs_manager_review"


# --------------------------------------------------- pre-send customer gate


def _link(app, customer_id: int, external_id: str) -> int:
    from mpp.database import Account, Destination

    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        destination = (
            session.query(Destination)
            .filter(Destination.external_id == external_id)
            .first()
        )
        if destination is None:
            destination = Destination(
                platform="mock",
                external_id=external_id,
                title=external_id,
                kind="channel",
                assigned_account_id=account.id,
                enabled=True,
                customer_id=customer_id,
            )
            session.add(destination)
        else:
            destination.customer_id = customer_id
        session.commit()
        return int(destination.id)


def _claim(app, source_id: int, destination_id: int, suffix: str):
    message_id = ingest(app, source_id, suffix=suffix).message_id
    app.queue.enqueue(message_id, [Route(destination_id, "channel_post")])
    with app.db.session() as session:
        from mpp.database import Destination

        account_id = session.get(Destination, destination_id).assigned_account_id
    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    return claimed


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ("suspend", "CUSTOMER_SUSPENDED"),
        ("quota", "CUSTOMER_QUOTA_EXHAUSTED"),
        ("balance", "CUSTOMER_NO_BALANCE"),
    ],
)
def test_pre_send_gate_blocks_with_zero_adapter_calls(app, source_id, mutation, code):
    from mpp.database import Customer, Delivery

    customer = app.customers.create_customer(
        f"gate-{mutation}", initial_credits=5, quota_limit=0
    )
    destination_id = _link(app, customer["id"], f"@gate-{mutation}")
    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    claimed = _claim(app, source_id, destination_id, f"pre-{mutation}")

    with app.db.session() as session:
        row = session.get(Customer, customer["id"])
        if mutation == "suspend":
            row.status = "suspended"
        elif mutation == "quota":
            row.quota_limit = 1
            row.quota_used = 1
        else:
            row.balance = 0
        session.commit()

    result = asyncio.run(app.delivery.process(claimed))

    assert result == "needs_manager_review"
    assert adapter.checks == [] and adapter.sends == 0, "no adapter call allowed"
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.last_error_code == code
        assert delivery.error_class == "permanent"
    debits = [
        tx for tx in app.customers.transactions(customer["id"]) if tx["kind"] == "debit"
    ]
    assert debits == []


def test_pre_send_gate_allows_a_healthy_customer_and_charges_exactly_once(app, source_id):
    from mpp.database import CreditTransaction, Delivery

    customer = app.customers.create_customer("gate-ok", initial_credits=5)
    destination_id = _link(app, customer["id"], "@gate-ok")
    adapter = _VerdictAdapter("permitted")
    app.adapters["mock"] = adapter
    claimed = _claim(app, source_id, destination_id, "pre-ok")

    assert asyncio.run(app.delivery.process(claimed)) == "published"
    assert adapter.sends == 1

    again = app.customers.charge_delivery(claimed.delivery_id, destination_id)
    assert again is not None and again["charged"] is False
    with app.db.session() as session:
        debits = (
            session.query(CreditTransaction)
            .filter(CreditTransaction.delivery_id == claimed.delivery_id)
            .count()
        )
        assert debits == 1
        assert session.get(Delivery, claimed.delivery_id).status == "published"


# ------------------------------------------------------------------- prune


def test_prune_dry_run_and_apply_keep_audit_and_pending_work(app, source_id):
    from mpp.core.prune import Pruner
    from mpp.database import (
        AuditLog,
        Delivery,
        DeliveryAttempt,
        MetricSample,
        TelegramUpdate,
    )

    old = utcnow() - timedelta(days=200)
    pending = make_delivery(app, source_id, suffix="prune-pending")
    pending_id = pending.delivery_id
    app.queue.release_claim(pending_id)

    with app.db.session() as session:
        session.add(MetricSample(name="old_metric", value=1.0, created_at=old))
        session.add(MetricSample(name="new_metric", value=2.0, created_at=utcnow()))
        session.add(
            TelegramUpdate(
                update_id=10,
                chat_id="@c",
                message_id="1",
                message_date=old,
                status="processed",
                received_at=old,
            )
        )
        session.add(
            TelegramUpdate(
                update_id=11,
                chat_id="@c",
                message_id="2",
                message_date=utcnow(),
                status="processed",
                received_at=utcnow(),
            )
        )
        session.add(AuditLog(actor="manager", action="keep_me"))
        session.commit()
        # An attempt belonging to the still-pending delivery must survive.
        session.add(
            DeliveryAttempt(
                delivery_id=pending_id,
                attempt_no=1,
                started_at=old,
                outcome="pending",
            )
        )
        session.commit()

    pruner = Pruner(app.db, media_dir=app.config.data_dir / "media")
    dry = pruner.run(dry_run=True, updates_keep=1)
    assert dry["dry_run"] is True
    assert dry["would_delete"]["metrics"] == 1
    with app.db.session() as session:
        assert (
            session.query(MetricSample)
            .filter(MetricSample.name == "old_metric")
            .count()
        ) == 1

    applied = pruner.run(dry_run=False, updates_keep=1)
    assert applied["deleted"]["metrics"] == 1
    assert applied["deleted"]["telegram_updates"] == 1
    assert applied["deleted"]["delivery_attempts"] == 0
    with app.db.session() as session:
        assert (
            session.query(MetricSample)
            .filter(MetricSample.name == "old_metric")
            .count()
        ) == 0
        assert (
            session.query(MetricSample)
            .filter(MetricSample.name == "new_metric")
            .count()
        ) == 1
        assert session.query(TelegramUpdate).count() == 1
        assert session.query(AuditLog).count() >= 1
        assert session.get(Delivery, pending_id).status == "pending"


# ---------------------------------------------------------------- logging


def test_late_registered_secret_is_redacted():
    from mpp.logging_setup import RedactionFilter

    redaction = RedactionFilter()
    redaction.add_secrets(["late-secret-value"])
    record = logging.LogRecord(
        "mpp", logging.INFO, __file__, 1, "value=%s", ("late-secret-value",), None
    )
    redaction.filter(record)
    assert "late-secret-value" not in record.getMessage()


def test_dashboard_html_never_embeds_the_token():
    from mpp.dashboard import HTML

    assert "__TOKEN__" not in HTML
