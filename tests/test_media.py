from __future__ import annotations

import time

from mpp.media import MediaStorage


def test_dedup_by_hash(tmp_path):
    storage = MediaStorage(tmp_path / "media")
    first = storage.put(b"same-bytes", "a.png", "image/png")
    second = storage.put(b"same-bytes", "b.png", "image/png")
    assert first.sha256 == second.sha256
    assert first.path == second.path
    assert first.path.exists()


def test_different_content_separate_files(tmp_path):
    storage = MediaStorage(tmp_path / "media")
    first = storage.put(b"one", "a.png")
    second = storage.put(b"two", "b.png")
    assert first.sha256 != second.sha256
    assert first.path != second.path


def test_path_for_and_read(tmp_path):
    storage = MediaStorage(tmp_path / "media")
    stored = storage.put(b"payload", "x.bin")
    assert storage.read(stored.sha256) == b"payload"
    assert storage.path_for(stored.sha256) == stored.path


def test_temp_cleanup(tmp_path):
    storage = MediaStorage(tmp_path / "media")
    old = storage.temp / "old.tmp"
    old.write_bytes(b"x")
    old_time = time.time() - 7200
    import os

    os.utime(old, (old_time, old_time))
    assert storage.cleanup_temp(older_than_seconds=3600) == 1
    assert not old.exists()
