"""Release-candidate hardening: SQLite concurrency settings and CLI version."""

from __future__ import annotations

import threading
import time

import pytest

from mpp.cli import main
from mpp.database.connection import Database


def test_sqlite_uses_wal_foreign_keys_and_a_long_busy_timeout(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'hardening.db').as_posix()}")
    try:
        db.init()
        with db.engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() >= 10_000
    finally:
        db.dispose()


def test_two_concurrent_writers_never_raise_database_is_locked(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'concurrent.db').as_posix()}")
    results: list[str] = []
    try:
        db.init()
        with db.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE probe (value TEXT)")

        def writer(value: str) -> None:
            with db.engine.begin() as connection:
                connection.exec_driver_sql(
                    "INSERT INTO probe (value) VALUES (?)", (value,)
                )
                # Hold the write lock long enough for the other writer to queue.
                time.sleep(0.3)
                results.append(value)

        first = threading.Thread(target=writer, args=("first",))
        second = threading.Thread(target=writer, args=("second",))
        first.start()
        time.sleep(0.1)
        second.start()
        first.join(timeout=10)
        second.join(timeout=10)

        assert not first.is_alive() and not second.is_alive()
        assert sorted(results) == ["first", "second"]
        with db.engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT COUNT(*) FROM probe").scalar() == 2
    finally:
        db.dispose()


def test_cli_exposes_the_version_without_loading_the_app(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert "MultiPlatformPublisher 3.0.0" in capsys.readouterr().out
