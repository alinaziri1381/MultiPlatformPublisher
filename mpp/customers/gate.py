"""The single definition of "may this customer's groups be sent to?".

Everything that answers that question reads this module: the engine's queue
claim (``CLAIM_SQL``), the worker-selection query (``account_ids_with_work``),
the customer list, the group-health screen and the period reminders. Each rule
carries its SQL form and its Python form on the same line, so the engine gate
and the UI verdict can never drift apart.

Two independent limits apply at the same time (never one instead of the other):

* the **period** quota (``quota_limit`` / ``quota_used`` over ``period_days``),
* the **daily** quota (``daily_limit`` / ``daily_used`` for one local day).

The daily counter belongs to a local calendar day. ``MPP_DAILY_RESET_HOUR``
(default ``0`` = local midnight) moves the reset boundary, and both the SQL
predicate and the Python predicate shift the day by the same number of hours,
so a delivery is never claimed in SQL while the UI says "allowed" (or the
other way round).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Local hour at which the daily quota window rolls over (0 = midnight).
DAILY_RESET_HOUR = max(0, min(23, int(os.environ.get("MPP_DAILY_RESET_HOUR", "0") or 0)))

# Shown wherever the reset time matters; the hour above is the only source.
DAILY_RESET_HINT_FA = (
    "نیمه‌شب به وقت محلی" if DAILY_RESET_HOUR == 0 else f"ساعت {DAILY_RESET_HOUR}:۰۰ به وقت محلی"
)


@dataclass(frozen=True)
class GateRule:
    """One reason a customer's deliveries must stay unsent.

    ``sql`` is a predicate over the customer row aliased ``{c}``; ``allows`` is
    the same predicate in Python, evaluated on a ``Customer`` instance.
    """

    reason: str
    sql: str
    allows: Callable[[Any], bool]


def daily_key(now: datetime | None = None) -> str:
    """The local day (``YYYY-MM-DD``) a daily counter belongs to."""
    current = now or datetime.now()
    return (current - timedelta(hours=DAILY_RESET_HOUR)).date().isoformat()


def _sql_today() -> str:
    return f"date('now','localtime','-{DAILY_RESET_HOUR} hours')"


GATE_RULES: tuple[GateRule, ...] = (
    GateRule(
        reason="suspended",
        sql="{c}.status = 'active'",
        allows=lambda customer: customer.status == "active",
    ),
    GateRule(
        # Onboarding: a subscriber whose two bots / mandatory channel / consent
        # are not all verified never sends, even while status is "active".
        # Customers without an onboarding checklist are unaffected.
        reason="onboarding",
        sql=(
            "({c}.onboarding_required = 0"
            " OR {c}.onboarding_state = 'verified')"
        ),
        allows=lambda customer: not (
            bool(getattr(customer, "onboarding_required", False))
            and str(getattr(customer, "onboarding_state", "incomplete")) != "verified"
        ),
    ),
    GateRule(
        reason="credit",
        sql="{c}.balance > 0",
        allows=lambda customer: int(customer.balance or 0) > 0,
    ),
    GateRule(
        reason="quota",
        sql="({c}.quota_limit = 0 OR {c}.quota_used < {c}.quota_limit)",
        allows=lambda customer: not (
            customer.quota_limit
            and int(customer.quota_used or 0) >= int(customer.quota_limit)
        ),
    ),
    GateRule(
        reason="daily",
        sql=(
            "({c}.daily_limit = 0"
            " OR {c}.daily_quota_enabled = 0"
            " OR {c}.daily_reset_on IS NULL"
            f" OR {{c}}.daily_reset_on != {_sql_today()}"
            " OR {c}.daily_used < {c}.daily_limit)"
        ),
        allows=lambda customer: not (
            customer.daily_limit
            and bool(getattr(customer, "daily_quota_enabled", True) is not False)
            and str(customer.daily_reset_on or "") == daily_key()
            and int(customer.daily_used or 0) >= int(customer.daily_limit)
        ),
    ),
)

# Engine error codes recorded when the pre-send gate stops a delivery.
CUSTOMER_ERROR_CODES: dict[str, str] = {
    "suspended": "CUSTOMER_SUSPENDED",
    "onboarding": "CUSTOMER_ONBOARDING_PENDING",
    "credit": "CUSTOMER_NO_BALANCE",
    "quota": "CUSTOMER_QUOTA_EXHAUSTED",
    "daily": "CUSTOMER_DAILY_QUOTA_EXHAUSTED",
}

# The customer-facing text for the one case the prompt names explicitly.
DAILY_EXHAUSTED_MESSAGE_FA = (
    "سهمیهٔ ارسال روزانهٔ شما تمام شده است. فردا دوباره تلاش کنید."
)

GATE_REASONS = frozenset(rule.reason for rule in GATE_RULES)
# Reasons that stop sending on their own (a suspended customer is handled as a
# status, not as a "service stopped" badge).
ENGINE_BLOCKED_REASONS = GATE_REASONS - {"suspended"}


def ensure_period(customer, clock: Callable[[], datetime] | None = None) -> bool:
    """Roll the usage period when it expired. Returns True when rolled.

    The single definition used by both the customer service and the engine's
    pre-send gate, so an expired period never looks like an exhausted quota.
    """
    now = clock or datetime.now
    days = max(1, int(getattr(customer, "period_days", 30) or 30))
    start = getattr(customer, "period_start", None) or now()
    current = now()
    if current < start + timedelta(days=days):
        return False
    customer.period_start = current
    customer.quota_used = 0
    customer.last_reminder_date = None
    return True


def ensure_daily(customer, now: datetime | None = None) -> bool:
    """Start a fresh daily counter when the local day changed.

    Returns True when the counter was reset. A new day is the *only* way the
    counter moves back to zero: an exhausted quota never carries unsent work
    into the next day (the deliveries stay ``pending``, they are not requeued),
    and restarting the app cannot reset it because the day is stored in the
    database.
    """
    today = daily_key(now)
    if str(getattr(customer, "daily_reset_on", "") or "") == today:
        return False
    customer.daily_reset_on = today
    customer.daily_used = 0
    return True


def daily_remaining(customer, now: datetime | None = None) -> int | None:
    """Messages left today (None = no daily limit)."""
    limit = int(getattr(customer, "daily_limit", 0) or 0)
    if not limit:
        return None
    used = 0 if str(getattr(customer, "daily_reset_on", "") or "") != daily_key(now) else int(
        getattr(customer, "daily_used", 0) or 0
    )
    return max(0, limit - used)


def customer_error_code(reason: str) -> str:
    """Engine code for a gate reason (never empty for a known reason)."""
    return CUSTOMER_ERROR_CODES.get(reason, "CUSTOMER_SERVICE_BLOCKED")


def blocked_reason(customer) -> str | None:
    """Why this customer's groups must not be sent to (None = allowed)."""
    if customer is None:
        return None
    for rule in GATE_RULES:
        if not rule.allows(customer):
            return rule.reason
    return None


def gate_sql(destination_customer_id: str = "destinations.customer_id") -> str:
    """The same rule as a SQL predicate over a destination's customer id."""
    inner = " AND ".join(rule.sql.format(c="c") for rule in GATE_RULES)
    return (
        f"({destination_customer_id} IS NULL OR EXISTS ("
        f"SELECT 1 FROM customers c "
        f"WHERE c.id = {destination_customer_id} AND {inner}))"
    )
