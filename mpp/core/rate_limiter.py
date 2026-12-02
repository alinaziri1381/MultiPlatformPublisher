"""Conservative, persistent, adaptive send pacing.

The forwarder is deliberately slow. Telegram punishes bursts with FloodWait
(and worse), so pacing is enforced in one place instead of relying on the
scheduler's batch sleeps:

* a hard interval floor derived from ``max_sends_per_minute`` (clamped, so a
  typo in the config cannot turn the app into a spammer),
* one send in flight at a time (the scheduler is serial by design),
* a persisted last-send timestamp, so restarting the process does not reset
  the clock and fire an immediate burst,
* an adaptive penalty: FloodWait raises the interval (never below Telegram's
  ``retry_after``), slow successes decay it back over time,
* a resume grace after a long idle/outage before the first send.

Nothing here guarantees Telegram immunity; it only guarantees the engine
never sends faster than the operator configured.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, replace

from ..database.clock import utcnow
from ..database.models import Setting

log = logging.getLogger(__name__)

HARD_MAX_PER_MINUTE = 20
MIN_SEND_INTERVAL_SECONDS = 3.0
MAX_PENALTY_SECONDS = 3600.0
SETTINGS_KEY = "send_rate_state"


@dataclass(frozen=True)
class SendPolicy:
    """Operator-facing pacing configuration (already safe by default)."""

    max_per_minute: int = 5
    adaptive: bool = True
    idle_reset_seconds: float = 300.0
    resume_grace_seconds: float = 30.0
    max_penalty_seconds: float = MAX_PENALTY_SECONDS
    enabled: bool = True

    def normalized(self) -> "SendPolicy":
        per_minute = max(1, min(HARD_MAX_PER_MINUTE, int(self.max_per_minute or 1)))
        return replace(
            self,
            max_per_minute=per_minute,
            idle_reset_seconds=max(60.0, float(self.idle_reset_seconds or 60.0)),
            resume_grace_seconds=max(0.0, float(self.resume_grace_seconds or 0.0)),
            max_penalty_seconds=max(
                MIN_SEND_INTERVAL_SECONDS, float(self.max_penalty_seconds or MAX_PENALTY_SECONDS)
            ),
        )

    @property
    def base_interval_seconds(self) -> float:
        policy = self.normalized()
        return max(MIN_SEND_INTERVAL_SECONDS, 60.0 / policy.max_per_minute)


class RateLimiter:
    """Serial pacing state, persisted in the `settings` table."""

    def __init__(self, db=None, policy: SendPolicy | None = None,
                 enabled: bool | None = None, clock=None) -> None:
        self.db = db
        self.policy = (policy or SendPolicy()).normalized()
        self.enabled = self.policy.enabled if enabled is None else bool(enabled)
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._loaded = False
        self._last_sent_at: float | None = None
        self._penalty_seconds = 0.0
        self._successes_since_penalty = 0

    # ------------------------------------------------------------- persistence

    def _load(self) -> None:
        if self._loaded or self.db is None:
            self._loaded = True
            return
        try:
            with self.db.session() as session:
                row = session.get(Setting, SETTINGS_KEY)
                if row is not None:
                    data = json.loads(row.value_json or "{}")
                    last = data.get("last_sent_at")
                    self._last_sent_at = float(last) if last is not None else None
                    self._penalty_seconds = max(0.0, float(data.get("penalty_seconds") or 0.0))
                    self._successes_since_penalty = int(
                        data.get("successes_since_penalty") or 0
                    )
            self._loaded = True
        except (TypeError, ValueError, json.JSONDecodeError):
            log.warning("send rate state is unreadable; starting from a clean state")
            self._loaded = True
        except Exception:  # noqa: BLE001 - pacing must never crash a send loop
            # A transient DB failure must not be mistaken for "never sent":
            # that would allow an immediate burst after a restart. Assume a
            # send just happened and retry the read on the next call.
            log.debug("could not load send rate state", exc_info=True)
            self._last_sent_at = float(self._clock())
            self._loaded = False

    def _save(self) -> None:
        if self.db is None:
            return
        payload = json.dumps(
            {
                "last_sent_at": self._last_sent_at,
                "penalty_seconds": round(self._penalty_seconds, 3),
                "successes_since_penalty": self._successes_since_penalty,
            }
        )
        try:
            with self.db.session() as session:
                row = session.get(Setting, SETTINGS_KEY)
                if row is None:
                    session.add(Setting(key=SETTINGS_KEY, value_json=payload))
                else:
                    row.value_json = payload
                    row.updated_at = utcnow()
                session.commit()
        except Exception:  # noqa: BLE001 - never block a send on bookkeeping
            log.debug("could not persist send rate state", exc_info=True)

    # ----------------------------------------------------------------- pacing

    @property
    def interval_seconds(self) -> float:
        self._load()
        return max(self.policy.base_interval_seconds, self._penalty_seconds)

    def delay_seconds(self) -> float:
        """How long the caller must wait before the next send (0 = now)."""
        if not self.enabled:
            return 0.0
        self._load()
        now = float(self._clock())
        with self._lock:
            if self._last_sent_at is None:
                return 0.0
            elapsed = now - self._last_sent_at
            if elapsed < 0:
                # Clock moved backwards: treat as a full interval rather than
                # allowing a burst based on a bogus timestamp.
                return self.interval_seconds
            wait = max(0.0, self.interval_seconds - elapsed)
            if elapsed >= self.policy.idle_reset_seconds:
                # First send after an outage/idle resumes gently.
                wait = max(wait, self.policy.resume_grace_seconds)
            return min(wait, self.policy.max_penalty_seconds)

    def record(self, status: str, error_code: str | None = None,
               retry_after: int | None = None) -> None:
        """Record one completed send attempt and adapt the interval."""
        if not self.enabled:
            return
        self._load()
        now = float(self._clock())
        code = (error_code or "").upper()
        with self._lock:
            self._last_sent_at = now
            if code == "FLOOD_WAIT":
                requested = float(retry_after or 30)
                raised = max(requested, self.interval_seconds * 2)
                self._penalty_seconds = min(
                    self.policy.max_penalty_seconds, max(self._penalty_seconds, raised)
                )
                self._successes_since_penalty = 0
                log.warning(
                    "send pacing slowed after FloodWait: %.0fs between sends",
                    self.interval_seconds,
                )
            elif status == "published":
                self._successes_since_penalty += 1
                if (
                    self.policy.adaptive
                    and self._penalty_seconds > 0
                    and self._successes_since_penalty >= 5
                ):
                    self._penalty_seconds = self._penalty_seconds / 2.0
                    if self._penalty_seconds < self.policy.base_interval_seconds:
                        self._penalty_seconds = 0.0
                    self._successes_since_penalty = 0
                    log.info(
                        "send pacing recovered: %.0fs between sends",
                        self.interval_seconds,
                    )
            elif status == "unknown_result":
                # Ambiguous: slow down too, never burst after timeouts.
                self._penalty_seconds = min(
                    self.policy.max_penalty_seconds,
                    max(self._penalty_seconds, self.policy.base_interval_seconds * 2),
                )
                self._successes_since_penalty = 0
            self._save()

    # ----------------------------------------------------------------- status

    def status(self) -> dict:
        self._load()
        return {
            "enabled": self.enabled,
            "max_per_minute": self.policy.max_per_minute,
            "effective_interval_seconds": round(self.interval_seconds, 2),
            "penalty_seconds": round(self._penalty_seconds, 2),
            "last_sent_at": self._last_sent_at,
            "adaptive": self.policy.adaptive,
            "resume_grace_seconds": self.policy.resume_grace_seconds,
        }
