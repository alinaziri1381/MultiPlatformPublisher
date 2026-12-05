"""Read-only check: does the hub migration leave a copy of the live DB intact?

The live database is never opened for writing. The script copies it (plus its
WAL sidecar) into a temporary directory, runs the real migrations there and
reports the row counts before/after, the recorded schema version and the hub
tables that appeared.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text

from mpp.database.migrations import initialize, pending_versions

TABLES = ("sources", "destinations", "deliveries", "publication_jobs", "customers")


def counts(engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            table: int(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0)
            for table in TABLES
        }


def main() -> int:
    source = Path("data/mpp.db")
    if not source.is_file():
        print("live database not found; nothing to compare")
        return 1
    workdir = Path(tempfile.mkdtemp(prefix="hub-migration-"))
    target = workdir / "copy.db"
    try:
        shutil.copy2(source, target)
        wal = source.with_name(source.name + "-wal")
        if wal.is_file():
            shutil.copy2(wal, target.with_name(target.name + "-wal"))
        engine = create_engine(f"sqlite:///{target.as_posix()}")
        before = counts(engine)
        pending = pending_versions(engine)
        initialize(engine)
        initialize(engine)  # idempotent: a second run applies nothing
        after = counts(engine)
        with engine.connect() as conn:
            version = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).scalar()
            hub_tables = [
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'hub_%' ORDER BY name")
                )
            ]
        print(f"pending before: {pending}")
        print(f"version after: {version}")
        print(f"counts before: {before}")
        print(f"counts after:  {after}")
        print(f"hub tables: {len(hub_tables)} -> {', '.join(hub_tables)}")
        return 0 if before == after else 2
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
