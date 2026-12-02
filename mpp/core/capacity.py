from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ..config import SchedulerConfig
from ..database.models import Account, Destination


def _window_minutes(start: str, end: str) -> int:
    sh, sm = (int(x) for x in start.split(":"))
    eh, em = (int(x) for x in end.split(":"))
    s_total = sh * 60 + sm
    e_total = eh * 60 + em
    if e_total > s_total:
        return e_total - s_total
    return (24 * 60 - s_total) + e_total


@dataclass(frozen=True)
class CapacityReport:
    window_hours: float
    per_account_per_hour: int
    per_account_per_day: int
    active_accounts: int
    effective_parallel_accounts: int
    enabled_destinations: int
    hottest_account_destinations: int
    target_posts_per_day: int
    target_deliveries_per_day: int
    fleet_daily_capacity: int
    bottleneck_hours_needed: float
    recommended_min_accounts: int
    feasible_in_window: bool
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_hours": self.window_hours,
            "per_account_per_hour": self.per_account_per_hour,
            "per_account_per_day": self.per_account_per_day,
            "active_accounts": self.active_accounts,
            "effective_parallel_accounts": self.effective_parallel_accounts,
            "enabled_destinations": self.enabled_destinations,
            "hottest_account_destinations": self.hottest_account_destinations,
            "target_posts_per_day": self.target_posts_per_day,
            "target_deliveries_per_day": self.target_deliveries_per_day,
            "fleet_daily_capacity": self.fleet_daily_capacity,
            "bottleneck_hours_needed": self.bottleneck_hours_needed,
            "recommended_min_accounts": self.recommended_min_accounts,
            "feasible_in_window": self.feasible_in_window,
            "warnings": list(self.warnings),
        }


def analyze_capacity(
    db,
    sched: SchedulerConfig,
    *,
    target_destinations: int | None = None,
    target_posts_per_day: int = 15,
) -> CapacityReport:
    """Compute exact throughput & Strict-Fixed-Mapping skew against the window."""
    win_min = _window_minutes(sched.window_start, sched.window_end)
    win_hours = round(win_min / 60.0, 2)

    batch_size = max(1, sched.batch_size)
    # Time for one full batch of `batch_size` deliveries on a single serial account:
    # (batch_size - 1) * batch_gap_seconds + inter_batch_gap_seconds (+ ~1s network overhead/send)
    cycle_seconds = (
        max(0, batch_size - 1) * max(0.0, sched.batch_gap_seconds)
        + max(0.0, sched.inter_batch_gap_seconds)
        + batch_size * 0.5
    )
    if cycle_seconds <= 0:
        per_acc_hour = 3600
    else:
        per_acc_hour = max(1, int((3600.0 / cycle_seconds) * batch_size))
    per_acc_day = int(per_acc_hour * (win_min / 60.0))

    with db.session() as session:
        accounts = session.query(Account).filter(Account.enabled.is_(True)).all()
        destinations = session.query(Destination).filter(Destination.enabled.is_(True)).all()

    by_account: dict[int, int] = {acc.id: 0 for acc in accounts}
    unassigned = 0
    for dest in destinations:
        if dest.assigned_account_id is None:
            unassigned += 1
        elif dest.assigned_account_id in by_account:
            by_account[dest.assigned_account_id] += 1

    active_accounts = len(accounts)
    eff_parallel = min(max(1, active_accounts), max(1, sched.max_concurrent_accounts))
    enabled_dest_count = target_destinations if target_destinations is not None else len(destinations)
    hottest = max(by_account.values(), default=0)
    if target_destinations is not None and active_accounts > 0 and target_destinations != len(destinations):
        hottest = math.ceil(target_destinations / eff_parallel)

    target_deliveries = enabled_dest_count * max(1, target_posts_per_day)
    fleet_capacity = per_acc_day * eff_parallel
    recommended_accounts = max(1, math.ceil(target_deliveries / max(1, per_acc_day)))

    hottest_deliveries = hottest * max(1, target_posts_per_day)
    bottleneck_hours = round(hottest_deliveries / max(1, per_acc_hour), 2) if hottest else 0.0

    warnings: list[str] = []
    if unassigned:
        warnings.append(f"{unassigned} مقصد فعال بدون اکانت اختصاصی (assigned_account_id) است.")
    if target_deliveries > fleet_capacity:
        warnings.append(
            f"ظرفیت روزانه ناوگان ({fleet_capacity} ارسال) کمتر از بار هدف "
            f"({target_deliveries} ارسال برای {enabled_dest_count} مقصد × {target_posts_per_day} پست) است؛ "
            f"حداقل {recommended_accounts} اکانت موازی پیشنهاد می‌شود."
        )
    if bottleneck_hours > win_hours:
        warnings.append(
            f"شلوغ‌ترین اکانت ({hottest} مقصد) به {bottleneck_hours} ساعت زمان نیاز دارد "
            f"که از پنجره {win_hours} ساعته بیشتر است (عدم توازن نگاشت ثابت)."
        )
    if recommended_accounts > sched.max_concurrent_accounts:
        warnings.append(
            f"مقدار max_concurrent_accounts={sched.max_concurrent_accounts} کمتر از "
            f"تعداد اکانت پیشنهادی ({recommended_accounts}) است."
        )

    feasible = (target_deliveries <= fleet_capacity) and (bottleneck_hours <= win_hours)
    return CapacityReport(
        window_hours=win_hours,
        per_account_per_hour=per_acc_hour,
        per_account_per_day=per_acc_day,
        active_accounts=active_accounts,
        effective_parallel_accounts=eff_parallel,
        enabled_destinations=enabled_dest_count,
        hottest_account_destinations=hottest,
        target_posts_per_day=target_posts_per_day,
        target_deliveries_per_day=target_deliveries,
        fleet_daily_capacity=fleet_capacity,
        bottleneck_hours_needed=bottleneck_hours,
        recommended_min_accounts=recommended_accounts,
        feasible_in_window=feasible,
        warnings=tuple(warnings),
    )
