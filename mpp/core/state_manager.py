from __future__ import annotations

import json
from typing import Any

from ..database.clock import utcnow
from ..database.models import AuditLog, Delivery, PublicationJob, Setting


class StateManager:
    GLOBAL_STOP_KEY = "global_stop"
    RESTORE_MARKER_KEY = "restore_pending_review"
    FIRST_RUN_KEY = "first_run_armed"  # real publishing allowed only after approval
    # Pausing forwarding stops sends only; collection and the panel keep working.
    FORWARD_PAUSED_KEY = "forwarding_paused"

    def __init__(self, db) -> None:
        self.db = db

    def recover(self) -> dict[str, int]:
        """Startup recovery: never auto-resend an interrupted publish."""
        counts = {"publishing_to_unknown": 0, "expired_jobs": 0, "expired_deliveries": 0}
        with self.db.session() as session:
            publishing = (
                session.query(Delivery).filter(Delivery.status == "publishing").all()
            )
            for delivery in publishing:
                delivery.status = "unknown_result"
                delivery.last_error_code = "INTERRUPTED_BY_RESTART"
                delivery.last_error_text = (
                    "process restarted while the request was on the wire; "
                    "automatic resend is forbidden"
                )
                delivery.updated_at = utcnow()
                counts["publishing_to_unknown"] += 1

            now = utcnow()
            jobs = (
                session.query(PublicationJob)
                .filter(
                    PublicationJob.status.in_(["queued", "running"]),
                    PublicationJob.expires_at.is_not(None),
                    PublicationJob.expires_at <= now,
                )
                .all()
            )
            for job in jobs:
                job.status = "expired"
                job.finished_at = now
                job.cancel_reason = "TTL_EXPIRED"
                counts["expired_jobs"] += 1
                for delivery in job.deliveries:
                    if delivery.status == "pending":
                        delivery.status = "stopped"
                        delivery.last_error_code = "TTL_EXPIRED"
                        counts["expired_deliveries"] += 1
            session.commit()
        return counts

    def set_global_stop(self, value: bool) -> None:
        with self.db.session() as session:
            setting = session.get(Setting, self.GLOBAL_STOP_KEY)
            if setting is None:
                session.add(Setting(key=self.GLOBAL_STOP_KEY, value_json=json.dumps(value)))
            else:
                setting.value_json = json.dumps(value)
                setting.updated_at = utcnow()
            session.commit()

    def is_global_stop(self) -> bool:
        with self.db.session() as session:
            setting = session.get(Setting, self.GLOBAL_STOP_KEY)
            if setting is None:
                return False
            try:
                return bool(json.loads(setting.value_json))
            except (TypeError, ValueError):
                return False

    def is_first_run_armed(self) -> bool:
        return self._flag(self.FIRST_RUN_KEY)

    def set_first_run_armed(self, value: bool) -> None:
        self._set_flag(self.FIRST_RUN_KEY, value)

    def _flag(self, key: str) -> bool:
        with self.db.session() as session:
            setting = session.get(Setting, key)
            if setting is None:
                return False
            try:
                return bool(json.loads(setting.value_json))
            except (TypeError, ValueError):
                return False

    def _set_flag(self, key: str, value: bool) -> None:
        with self.db.session() as session:
            setting = session.get(Setting, key)
            if setting is None:
                session.add(Setting(key=key, value_json=json.dumps(bool(value))))
            else:
                setting.value_json = json.dumps(bool(value))
                setting.updated_at = utcnow()
            session.commit()

    def is_forwarding_paused(self) -> bool:
        return self._flag(self.FORWARD_PAUSED_KEY)

    def set_forwarding_paused(self, value: bool) -> None:
        self._set_flag(self.FORWARD_PAUSED_KEY, value)

    def mark_restore_pending(self) -> None:
        with self.db.session() as session:
            setting = session.get(Setting, self.RESTORE_MARKER_KEY)
            if setting is None:
                session.add(Setting(key=self.RESTORE_MARKER_KEY, value_json="true"))
            else:
                setting.value_json = "true"
            session.commit()

    def audit(self, actor: str, action: str, target_type: str = "",
              target_id: str | int = "", detail: dict[str, Any] | None = None) -> None:
        with self.db.session() as session:
            session.add(
                AuditLog(
                    actor=actor,
                    action=action,
                    target_type=target_type,
                    target_id=str(target_id),
                    detail_json=json.dumps(detail or {}, ensure_ascii=False, default=str),
                )
            )
            session.commit()
