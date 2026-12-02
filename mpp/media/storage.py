from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StoredFile:
    sha256: str
    path: Path
    size_bytes: int
    mime_type: str
    filename: str


def guess_mime(filename: str, default: str = "application/octet-stream") -> str:
    import mimetypes

    guessed, _ = mimetypes.guess_type(filename)
    return guessed or default


class MediaStorage:
    """Content-addressed local storage: media/storage/<sha[:2]>/<sha>.<ext>."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.blobs = root / "storage"
        self.temp = root / "temp"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.temp.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes, filename: str = "file.bin",
            mime_type: str | None = None) -> StoredFile:
        digest = hashlib.sha256(data).hexdigest()
        suffix = Path(filename).suffix[:16]
        target = self.blobs / digest[:2] / f"{digest}{suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            tmp = target.with_suffix(target.suffix + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        return StoredFile(
            sha256=digest,
            path=target,
            size_bytes=len(data),
            mime_type=mime_type or guess_mime(filename),
            filename=Path(filename).name,
        )

    def path_for(self, sha256: str) -> Path:
        matches = list((self.blobs / sha256[:2]).glob(f"{sha256}.*"))
        if not matches:
            raise FileNotFoundError(f"media asset not found: {sha256}")
        return matches[0]

    def read(self, sha256: str) -> bytes:
        return self.path_for(sha256).read_bytes()

    def cleanup_temp(self, older_than_seconds: int = 3600) -> int:
        import time

        cutoff = time.time() - older_than_seconds
        removed = 0
        for path in self.temp.iterdir():
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        return removed
