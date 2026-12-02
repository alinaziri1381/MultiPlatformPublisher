from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)


class TempManager:
    """Per-job temporary files with automatic cleanup."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def file(self, suffix: str = ".tmp") -> Iterator[Path]:
        path = self.root / f"{uuid.uuid4().hex}{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            yield path
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError:  # still open by the sender: the sweeper retries
                log.debug("could not remove %s", path, exc_info=True)

    def cleanup(self, older_than_seconds: int = 3600) -> int:
        cutoff = time.time() - older_than_seconds
        removed = 0
        for path in self.root.iterdir():
            if path.is_file() and path.stat().st_mtime < cutoff:
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError:  # still open by the sender: the sweeper retries
                    log.debug("could not remove %s", path, exc_info=True)
        return removed


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
