from __future__ import annotations

import pytest

from mpp.security import CryptoBox, CryptoError, MasterKeyManager


def test_encrypt_decrypt_roundtrip(tmp_path):
    box = CryptoBox(b"\x01" * 32)
    blob = box.encrypt_text("hello world", aad=b"context")
    assert blob != b"hello world"
    assert box.decrypt_text(blob, aad=b"context") == "hello world"


def test_tampered_ciphertext_fails():
    box = CryptoBox(b"\x02" * 32)
    blob = bytearray(box.encrypt(b"secret"))
    blob[-1] ^= 0xFF
    with pytest.raises(CryptoError):
        box.decrypt(bytes(blob))


def test_wrong_aad_fails():
    box = CryptoBox(b"\x03" * 32)
    blob = box.encrypt(b"secret", aad=b"one")
    with pytest.raises(CryptoError):
        box.decrypt(blob, aad=b"two")


def test_master_key_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("MPP_MASTER_KEY", "ab" * 32)
    manager = MasterKeyManager(tmp_path / "master.key")
    key, source = manager.load_or_create()
    assert len(key) == 32
    assert source == "env"


def test_master_key_plaintext_fallback(tmp_path, monkeypatch):
    # Force the no-DPAPI path so the fallback contract is tested on Windows too.
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: False)
    manager = MasterKeyManager(tmp_path / "master.key", allow_plaintext_fallback=True)
    key, source = manager.load_or_create()
    assert len(key) == 32
    assert source == "plaintext"
    key2, _ = manager.load_or_create()
    assert key2 == key


def test_master_key_refuses_without_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: False)
    manager = MasterKeyManager(tmp_path / "master.key", allow_plaintext_fallback=False)
    with pytest.raises(CryptoError):
        manager.load_or_create()


def _fake_unprotect(blob: bytes) -> bytes:
    if not blob.startswith(b"DPAPI:"):
        raise OSError("not a DPAPI blob")
    return blob[len(b"DPAPI:"):]


def test_plaintext_key_is_rewrapped_with_dpapi_and_backup(tmp_path, monkeypatch):
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: False)
    path = tmp_path / "master.key"
    manager = MasterKeyManager(path, allow_plaintext_fallback=True)
    key, source = manager.load_or_create()
    assert source == "plaintext"
    assert path.read_bytes() == key

    # DPAPI becomes available (Windows default is now fallback=false).
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: True)
    monkeypatch.setattr("mpp.security.crypto.protect", lambda value: b"DPAPI:" + value)
    monkeypatch.setattr("mpp.security.crypto.unprotect", _fake_unprotect)
    backups = tmp_path / "backups"
    new_key, new_source = manager.ensure_protected(backups)
    assert new_key == key
    assert new_source == "dpapi"
    assert path.read_bytes() == b"DPAPI:" + key
    saved = list(backups.glob("master.key.pre-dpapi-*.bak"))
    assert len(saved) == 1
    assert saved[0].read_bytes() == key
    # The same credentials are still readable with the same key bytes.
    assert CryptoBox(new_key).decrypt_text(CryptoBox(key).encrypt_text("x")) == "x"


def test_raw_key_on_windows_is_still_read_and_migrated(tmp_path, monkeypatch):
    path = tmp_path / "master.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    key = bytes(range(32))
    path.write_bytes(key)

    def _boom(_blob):
        raise OSError("not a DPAPI blob")

    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: True)
    monkeypatch.setattr("mpp.security.crypto.unprotect", _boom)
    monkeypatch.setattr("mpp.security.crypto.protect", lambda value: b"DPAPI:" + value)
    manager = MasterKeyManager(path, allow_plaintext_fallback=False)
    loaded, source = manager.load_or_create()
    assert loaded == key
    assert source == "plaintext"

    monkeypatch.setattr("mpp.security.crypto.unprotect", _fake_unprotect)
    migrated, source = manager.ensure_protected(tmp_path / "backups")
    assert migrated == key
    assert source == "dpapi"
    assert path.read_bytes() == b"DPAPI:" + key
