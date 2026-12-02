from __future__ import annotations

import asyncio
from datetime import timedelta

from mpp.config import MaintenanceConfig
from mpp.core.prune import Pruner
from mpp.database import AuditLog, MetricSample
from mpp.database.clock import utcnow


def _old_metrics(app, count: int) -> None:
    with app.db.session() as session:
        for index in range(count):
            session.add(
                MetricSample(
                    name=f"old-{index}",
                    value=1,
                    created_at=utcnow() - timedelta(days=90),
                )
            )
        session.commit()


def _actions(app) -> list[str]:
    with app.db.session() as session:
        return [row.action for row in session.query(AuditLog).all()]


def test_prune_never_deletes_more_than_the_hard_cap(app):
    _old_metrics(app, 5)
    report = Pruner(app.db, media_dir=app.config.data_dir / "media").run(
        dry_run=False,
        metrics_days=1,
        max_deletions=2,
    )

    assert report["dry_run"] is False
    assert report["deleted"]["metrics"] == 2
    assert report["skipped_due_to_cap"] == 3
    with app.db.session() as session:
        assert session.query(MetricSample).count() == 3


def test_prune_dry_run_reports_the_cap_without_deleting(app):
    _old_metrics(app, 4)
    report = Pruner(app.db).run(
        dry_run=True, metrics_days=1, max_deletions=1
    )

    assert report["would_delete"]["metrics"] == 1
    assert report["skipped_due_to_cap"] == 3
    with app.db.session() as session:
        assert session.query(MetricSample).count() == 4


def test_automatic_prune_and_recheck_are_audited(app):
    app.run_auto_prune()
    asyncio.run(app.run_auto_recheck())
    actions = _actions(app)
    assert "maintenance_prune" in actions
    assert "maintenance_recheck" in actions


def test_maintenance_defaults_have_age_and_retry_limits():
    maintenance = MaintenanceConfig()
    assert maintenance.enabled is True
    assert maintenance.recheck_max_age_hours == 24
    assert maintenance.recheck_retry_cap >= 1
    assert maintenance.prune_max_deletions > 0
