from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite-friendly, comparable everywhere)."""
    return datetime.now(UTC).replace(tzinfo=None)
