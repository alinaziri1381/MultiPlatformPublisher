from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from mpp.app import App
from mpp.security import CryptoError, MasterKeyManager
from mpp.security.key_escrow import (
    KeyEscrowError,
    export_key,
    import_key,
    key_fingerprint,
)


def test_key_escrow_roundtrip(tmp_path):
    key = bytes(range(32))
    target = tmp_path / "master.escrow"
    record = export_key(key, target, "a-long-enough-passphrase")
    assert record["fingerprint"] == key_fingerprint(key)
    assert import_key(target, "a-long-enough-passphrase") == key
    assert target.read_text(encoding="utf-8").find(key.hex()) == -1


def test_key_escrow_wrong_passphrase_fails(tmp_path):
    target = tmp_path / "master.escrow"
    export_key(b"\x05" * 32, target, "correct-passphrase")
    with pytest.raises(KeyEscrowError):
        import_key(target, "wrong-passphrase")


def test_key_escrow_tamper_fails(tmp_path):
    target = tmp_path / "master.escrow"
    export_key(b"\x06" * 32, target, "correct-passphrase")
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["ciphertext"] = (
        ("00" if payload["ciphertext"][:2] != "00" else "11")
        + payload["ciphertext"][2:]
    )
    target.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(KeyEscrowError):
        import_key(target, "correct-passphrase")


def test_short_escrow_passphrase_is_rejected(tmp_path):
    with pytest.raises(KeyEscrowError):
        export_key(b"\x07" * 32, tmp_path / "x.escrow", "short")


def test_load_existing_never_creates_a_key(tmp_path, monkeypatch):
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: False)
    path = tmp_path / "master.key"
    manager = MasterKeyManager(path, allow_plaintext_fallback=True)
    with pytest.raises(CryptoError):
        manager.load_existing()
    assert not path.exists()


def test_write_and_load_existing_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr("mpp.security.crypto.is_windows", lambda: False)
    path = tmp_path / "master.key"
    manager = MasterKeyManager(path, allow_plaintext_fallback=True)
    key = b"\x08" * 32
    assert manager.write_key(key) == "plaintext"
    assert manager.load_existing() == (key, "plaintext")


def test_key_import_refuses_a_key_that_does_not_match_the_database(
    config, monkeypatch, capsys, tmp_path
):
    from mpp import cli as cli_module

    app = App(config, configure_logs=False)
    try:
        from mpp.database import Account

        with app.db.session() as session:
            account = Account(platform="telegram", label="bot", kind="bot")
            session.add(account)
            session.commit()
            account_id = int(account.id)
        app.credentials.set_bot_token(account_id, "bot", "1234567890:AA-existing-token-1234567890")
        original_key, _ = MasterKeyManager(
            config.security.master_key_path, allow_plaintext_fallback=True
        ).load_existing()
    finally:
        app.close()

    escrow = tmp_path / "wrong.escrow"
    export_key(b"\x09" * 32, escrow, "a-long-enough-passphrase")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "a-long-enough-passphrase")

    rc = cli_module.cmd_key_import(
        SimpleNamespace(path=str(escrow), confirm=True), config
    )
    assert rc == 1
    assert "does not decrypt" in capsys.readouterr().out
    current_key, _ = MasterKeyManager(
        config.security.master_key_path, allow_plaintext_fallback=True
    ).load_existing()
    assert current_key == original_key
