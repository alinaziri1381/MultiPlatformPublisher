from __future__ import annotations

import asyncio
from datetime import datetime

from mpp.config import SchedulerConfig
from mpp.core import Scheduler


def test_window_boundaries():
    scheduler = Scheduler(None, None, None, SchedulerConfig(window_enabled=True))
    assert scheduler.in_window(datetime(2026, 1, 1, 9, 59)) is False
    assert scheduler.in_window(datetime(2026, 1, 1, 10, 0)) is True
    assert scheduler.in_window(datetime(2026, 1, 1, 21, 59)) is True
    assert scheduler.in_window(datetime(2026, 1, 1, 22, 0)) is False


def test_window_overnight():
    scheduler = Scheduler(
        None, None, None,
        SchedulerConfig(window_enabled=True, window_start="22:00", window_end="06:00"),
    )
    assert scheduler.in_window(datetime(2026, 1, 1, 23, 0)) is True
    assert scheduler.in_window(datetime(2026, 1, 1, 5, 0)) is True
    assert scheduler.in_window(datetime(2026, 1, 1, 12, 0)) is False


def test_run_once_processes_one_delivery_per_account(app):
    app.seed_demo(count=2)
    app.scheduler.clock = lambda: datetime(2026, 1, 1, 12, 0)
    processed = asyncio.run(app.scheduler.run_once())
    assert processed == 1
    assert app.queue.stats()["pending"] == 1


def test_run_once_does_not_sleep_through_floodwait_penalty(app):
    """A manual tick reports the pacing pause instead of blocking for an hour."""
    import time

    from mpp.core.rate_limiter import RateLimiter, SendPolicy

    app.seed_demo(count=1)
    limiter = RateLimiter(
        db=None,
        policy=SendPolicy(max_per_minute=5, max_penalty_seconds=3600),
        clock=lambda: 1_000.0,
    )
    limiter.record("failed", "FLOOD_WAIT", retry_after=3600)
    app.scheduler.rate_limiter = limiter

    started = time.monotonic()
    assert asyncio.run(app.scheduler.run_once(force=True)) == 0
    assert time.monotonic() - started < 2
    assert app.queue.stats()["pending"] == 1


def test_run_once_outside_window(app):
    from mpp.config import SchedulerConfig

    app.scheduler.config = SchedulerConfig(window_enabled=True)
    app.seed_demo(count=1)
    app.scheduler.clock = lambda: datetime(2026, 1, 1, 23, 0)
    assert asyncio.run(app.scheduler.run_once()) == 0
