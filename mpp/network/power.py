"""Keep the Windows machine awake while the publishing engine is running.

The scheduler must not fall behind because the PC went to sleep. This module
uses SetThreadExecutionState (same thread as the asyncio loop), so sleeping is
blocked only for the lifetime of the running process.
"""

from __future__ import annotations

import ctypes
import logging
import os

log = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def prevent_sleep() -> bool:
    """Ask Windows not to sleep/hibernate while the engine runs."""
    if os.name != "nt":
        return False
    try:
        result = ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        )
    except Exception:  # noqa: BLE001 - never crash the engine over power state
        log.exception("could not request sleep prevention")
        return False
    if not result:
        log.warning("SetThreadExecutionState refused the sleep-prevention request")
        return False
    log.info("sleep prevention enabled (engine is running)")
    return True


def allow_sleep() -> None:
    """Release the sleep-prevention request."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except Exception:  # noqa: BLE001 - best effort on shutdown
        log.exception("could not release sleep prevention")
