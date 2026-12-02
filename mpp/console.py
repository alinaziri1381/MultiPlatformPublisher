"""Shared output/validation helpers for the owner console commands.

Every operations command must work in two modes: a padded table for a human
and stable JSON for scripts (``--json``). Validation errors return exit code 2
with one readable line on stderr; the command never prints a raw secret.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .app import App
from .logging_setup import redact_text


def print_table(rows: Iterable[dict[str, Any]], columns: list[str]) -> None:
    rows = list(rows)
    if not rows:
        print("(empty)")
        return
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in columns}
    print(" | ".join(c.ljust(widths[c]) for c in columns))
    print("-+-".join("-" * widths[c] for c in columns))
    for row in rows:
        print(" | ".join(str(row.get(c, "")).ljust(widths[c]) for c in columns))


def emit_rows(args, rows: Iterable[dict[str, Any]], columns: list[str], *,
              empty: str = "(empty)") -> int:
    rows = list(rows)
    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
        return 0
    if not rows:
        print(empty)
        return 0
    print_table(rows, columns)
    return 0


def emit_result(args, payload: dict[str, Any], message: str) -> int:
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        print(message)
    return 0


def fail(message: str, code: int = 2) -> int:
    print(f"error: {redact_text(str(message))}", file=sys.stderr)
    return code


def guarded(func: Callable[[Any, Any], int]) -> Callable[[Any, Any], int]:
    """Turn owner-facing validation errors into exit code 2, never a traceback."""

    def wrapper(args, config) -> int:
        try:
            return int(func(args, config) or 0)
        except ValueError as exc:
            return fail(exc)

    wrapper.__name__ = getattr(func, "__name__", "console_command")
    wrapper.__doc__ = func.__doc__
    return wrapper


@contextmanager
def open_app(config) -> Iterator[App]:
    app = App(config)
    try:
        yield app
    finally:
        app.close()


def secret_input(args, file_attr: str, value_attr: str, prompt: str) -> str:
    """Read a secret from ``--*-file``, a flag, or a hidden interactive prompt."""
    raw_path = str(getattr(args, file_attr, "") or "").strip()
    if raw_path:
        source = Path(raw_path)
        if not source.is_file():
            raise ValueError(f"secret file not found: {source}")
        if source.stat().st_size > 1024 * 1024:
            raise ValueError("secret file is unexpectedly large")
        return source.read_text(encoding="utf-8").strip()
    value = str(getattr(args, value_attr, "") or "").strip()
    if value:
        return value
    import getpass

    return getpass.getpass(prompt).strip()


def require_confirm(args, action: str) -> None:
    if not getattr(args, "confirm", False):
        raise ValueError(f"refusing to {action} without --confirm")


def resolve_customer(app: App, value: str) -> dict[str, Any]:
    for row in app.customers.list_customers():
        if str(row["id"]) == str(value) or row["code"] == value:
            return row
    raise ValueError(f"customer not found: {value}")