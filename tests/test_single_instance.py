from __future__ import annotations

import pytest

from mpp.security import SingleInstance, SingleInstanceError


def test_second_instance_is_rejected(tmp_path):
    lock = tmp_path / "mpp.lock"
    first = SingleInstance("test", lock_path=lock)
    assert first.acquire() is True

    second = SingleInstance("test", lock_path=lock)
    assert second.acquire() is False

    first.release()
    third = SingleInstance("test", lock_path=lock)
    assert third.acquire() is True
    third.release()


def test_context_manager_raises(tmp_path):
    lock = tmp_path / "mpp.lock"
    with (
        SingleInstance("test", lock_path=lock),
        pytest.raises(SingleInstanceError),
        SingleInstance("test", lock_path=lock),
    ):
        pass
