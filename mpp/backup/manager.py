from __future__ import annotations

import hashlib
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from ..database.clock import utcnow
from ..database.models import Backup
from ..security import CryptoBox

log = logging.getLogger(__name__)


class BackupError(RuntimeError):
    pass


class BackupManager:
    BACKUP_AAD = b"mpp-backup-v1"

    def __init__(self, db, backup_dir: Path, crypto: CryptoBox,
                 keep_daily: int = 7, keep_weekly: int = 4, metrics=None) -> None:
        self.db = db
        self.backup_dir = backup_dir
        self.crypto = crypto
        self.keep_daily = keep_daily
        self.keep_weekly = keep_weekly
        self.metrics = metrics
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def _db_path(self) -> Path:
        url = make_url(self.db.url)
        if url.get_backend_name() != "sqlite":
            raise BackupError("backup is implemented for the SQLite backend only")
        return Path(url.database)

    def create(self, kind: str = "manual") -> dict:
        db_path = self._db_path()
        if not db_path.exists():
            raise BackupError(f"database file not found: {db_path}")

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        plain = self.backup_dir / f".plain-{timestamp}-{uuid.uuid4().hex[:6]}.db"

        source = sqlite3.connect(db_path)
        destination = sqlite3.connect(plain)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()

        try:
            encrypted = self.crypto.encrypt(plain.read_bytes(), aad=self.BACKUP_AAD)
        finally:
            plain.unlink(missing_ok=True)

        target = self.backup_dir / f"mpp-{timestamp}-{kind}.enc"
        target.write_bytes(encrypted)

        record = {
            "path": str(target),
            "size_bytes": target.stat().st_size,
            "sha256": hashlib.sha256(encrypted).hexdigest(),
            "kind": kind,
        }
        with self.db.session() as session:
            session.add(
                Backup(
                    path=record["path"],
                    size_bytes=record["size_bytes"],
                    sha256=record["sha256"],
                    kind=kind,
                )
            )
            session.commit()

        self.apply_retention()
        if self.metrics is not None:
            self.metrics.incr("backup_created")
        return record

    def decrypt_to_temp(self, path: Path) -> Path:
        data = path.read_bytes()
        plain = self.crypto.decrypt(data, aad=self.BACKUP_AAD)
        target = self.backup_dir / f"restore-{uuid.uuid4().hex[:8]}.db"
        target.write_bytes(plain)

        connection = sqlite3.connect(target)
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            connection.close()
        if result != "ok":
            target.unlink(missing_ok=True)
            raise BackupError(f"backup failed integrity check: {result}")
        return target

    def last_backup_age(self) -> float | None:
        with self.db.session() as session:
            latest = session.query(Backup).order_by(Backup.created_at.desc()).first()
            if latest is None or latest.created_at is None:
                return None
            return max(0.0, (utcnow() - latest.created_at).total_seconds())

    def maybe_auto_backup(self, interval_seconds: float = 86400.0) -> dict | None:
        age = self.last_backup_age()
        if age is None or age >= interval_seconds:
            return self.create(kind="auto")
        return None

    def apply_retention(self) -> int:
        files = sorted(
            (p for p in self.backup_dir.glob("mpp-*.enc") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        keep = set(files[: self.keep_daily])

        # Keep one backup per ISO week for up to keep_weekly weeks.
        weeks: dict[str, Path] = {}
        for path in files[self.keep_daily:]:
            week = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isocalendar()[:2]
            if week not in weeks:
                weeks[week] = path
        keep.update(list(weeks.values())[: self.keep_weekly])

        removed = 0
        for path in files:
            if path not in keep:
                path.unlink(missing_ok=True)
                removed += 1
        return removed
