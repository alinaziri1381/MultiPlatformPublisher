"""Bootstrap for the standalone MPP Studio desktop app.

The engine lock is the same ``Global\\MultiPlatformPublisher`` mutex the CLI and
the Tk panel use. That gives exactly one owner of polling/publishing: if the
main app is already running, Studio opens as a live read-only console; if not,
Studio starts the engine itself and becomes the primary app.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from PySide6.QtWidgets import QApplication

from ..security import SingleInstance, SingleInstanceError
from . import theme
from .context import StudioContext
from .window import MainWindow

log = logging.getLogger(__name__)


def _start_engine(app) -> None:
    def runner() -> None:
        try:
            asyncio.run(app.run_forever())
        except Exception:
            log.exception("studio engine stopped unexpectedly")

    threading.Thread(target=runner, name="studio-engine", daemon=True).start()


def run(app) -> int:
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    theme.apply_theme(application)

    lock = SingleInstance(
        "Global\\MultiPlatformPublisher",
        lock_path=app.config.data_dir / "mpp.lock",
    )
    owns_engine = False
    try:
        owns_engine = lock.acquire()
    except SingleInstanceError as exc:
        log.warning("studio engine lock failed: %s", exc)
    if owns_engine:
        _start_engine(app)
    else:
        log.info("engine is owned by another process; Studio opens read-only")

    ctx = StudioContext(app)
    window = MainWindow(ctx)
    window.engine_lock = lock
    window.owns_engine = owns_engine
    window.setWindowTitle(
        "MPP Studio — مرکز فرمان فوروارد هوشمند"
        + ("" if owns_engine else " (نمایشگر زنده)")
    )
    window.show()
    return int(application.exec())
