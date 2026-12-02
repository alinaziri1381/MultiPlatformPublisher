"""Migrate the owner's live database in place (no rows are ever deleted)."""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from mpp.config import load_config
from mpp.database import Database, initialize, migrate
from mpp.database.migrations import (
    SCHEMA_VERSION,
    _recorded_version,
    pending_versions,
)

config = load_config()
url = config.db.url
path = Path(url.replace("sqlite:///", "").replace("sqlite://", ""))
if not path.is_absolute():
    path = (config.root / path).resolve()
print(f"database   : {path}")
print(f"exists     : {path.exists()}")

backup_dir = config.root / "data" / "backups"
backup_dir.mkdir(parents=True, exist_ok=True)
backup = backup_dir / "pre-v9-backup.db"
if path.exists() and not backup.exists():
    shutil.copy2(path, backup)
    print(f"backup     : {backup} ({backup.stat().st_size} bytes)")

if path.exists():
    check = sqlite3.connect(str(path))
    print("quick_check:", check.execute("PRAGMA quick_check").fetchone()[0])
    before_customers = check.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    before_deliveries = check.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0]
    check.close()
else:
    before_customers = before_deliveries = 0

database = Database(url)
initialize(database.engine)
migrate(database.engine)
print("code       :", SCHEMA_VERSION)
print("recorded   :", _recorded_version(database.engine))
print("pending    :", pending_versions(database.engine))

check = sqlite3.connect(str(path))
tables = {
    row[0]
    for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")
}
required = {
    "api_credentials", "tunnel_profiles", "customer_destinations",
    "repetition_chains", "repetition_messages", "moderation_rules",
    "moderation_events", "helpers", "helper_tasks", "subscription_plans",
}
print("missing    :", sorted(required - tables) or "none")
print("rules      :", check.execute("SELECT COUNT(*) FROM moderation_rules").fetchone()[0])
print("plans      :", [
    tuple(row) for row in check.execute(
        "SELECT code, group_limit FROM subscription_plans ORDER BY id"
    )
])
print("customers  :", check.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
      f"(was {before_customers})")
print("deliveries :", check.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0],
      f"(was {before_deliveries})")
print("quick_check:", check.execute("PRAGMA quick_check").fetchone()[0])
check.close()
database.engine.dispose()
