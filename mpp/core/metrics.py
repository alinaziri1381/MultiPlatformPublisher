from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import func

from ..database.clock import utcnow
from ..database.models import MetricSample


class Metrics:
    """Append-only local metrics (counters) with Prometheus export."""

    def __init__(self, db) -> None:
        self.db = db

    def incr(self, name: str, value: float = 1.0, **labels) -> None:
        with self.db.session() as session:
            session.add(
                MetricSample(
                    name=name,
                    value=float(value),
                    labels_json=json.dumps(labels, ensure_ascii=False, default=str),
                )
            )
            session.commit()

    def sum(self, name: str, since: datetime | None = None) -> float:
        with self.db.session() as session:
            query = session.query(
                func.coalesce(func.sum(MetricSample.value), 0.0)
            ).filter(MetricSample.name == name)
            if since is not None:
                query = query.filter(MetricSample.created_at >= since)
            return float(query.scalar() or 0.0)

    def totals(self, since: datetime | None = None) -> dict[str, float]:
        with self.db.session() as session:
            query = session.query(MetricSample.name, func.sum(MetricSample.value))
            if since is not None:
                query = query.filter(MetricSample.created_at >= since)
            return {name: float(value or 0.0) for name, value in query.group_by(MetricSample.name).all()}

    def snapshot(self, hours: float = 24.0) -> dict[str, float]:
        since = utcnow() - timedelta(hours=hours)
        return self.totals(since=since)

    def prometheus(self, hours: float = 24.0) -> str:
        lines: list[str] = []
        for name, value in sorted(self.snapshot(hours).items()):
            metric_name = f"mpp_{name}"
            lines.append(f"# TYPE {metric_name} gauge")
            lines.append(f"{metric_name} {value:g}")
        return "\n".join(lines) + "\n"
