"""Portable, passphrase-encrypted escrow for the DPAPI master key.

DPAPI binds the key to one Windows user/machine.  A disaster-recovery copy must
therefore be encrypted with a secret that survives that boundary.  This module
uses scrypt + AES-256-GCM and never logs or prints the key or passphrase.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT_VERSION = 1
AAD = b"mpp-key-escrow-v1"
MIN_PASSPHRASE = 10
_ALLOWED_N = {2**14, 2**15, 2**16}


class KeyEscrowError(RuntimeError):
    pass


def key_fingerprint(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:16]


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(
        passphrase.encode("utf-8")
    )


def export_key(key: bytes, path: Path, passphrase: str) -> dict:
    if len(key) != 32:
        raise KeyEscrowError("master key must be 32 bytes")
    if len(passphrase) < MIN_PASSPHRASE:
        raise KeyEscrowError(
            f"passphrase must be at least {MIN_PASSPHRASE} characters"
        )
    salt = os.urandom(16)
    nonce = os.urandom(12)
    n, r, p = 2**14, 8, 1
    derived = _derive(passphrase, salt, n, r, p)
    ciphertext = AESGCM(derived).encrypt(nonce, key, AAD)
    payload = {
        "version": FORMAT_VERSION,
        "kdf": "scrypt",
        "n": n,
        "r": r,
        "p": p,
        "salt": salt.hex(),
        "nonce": nonce.hex(),
        "ciphertext": ciphertext.hex(),
        "fingerprint": key_fingerprint(key),
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return {"path": str(path), "fingerprint": payload["fingerprint"]}


def import_key(path: Path, passphrase: str) -> bytes:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KeyEscrowError(f"cannot read key escrow file: {exc}") from exc
    if payload.get("version") != FORMAT_VERSION or payload.get("kdf") != "scrypt":
        raise KeyEscrowError("unsupported key escrow format")
    try:
        n = int(payload["n"])
        r = int(payload["r"])
        p = int(payload["p"])
        salt = bytes.fromhex(payload["salt"])
        nonce = bytes.fromhex(payload["nonce"])
        ciphertext = bytes.fromhex(payload["ciphertext"])
    except (KeyError, TypeError, ValueError) as exc:
        raise KeyEscrowError("malformed key escrow file") from exc
    if n not in _ALLOWED_N or r != 8 or p not in {1, 2, 3, 4}:
        raise KeyEscrowError("unsupported scrypt parameters")
    try:
        key = AESGCM(_derive(passphrase, salt, n, r, p)).decrypt(nonce, ciphertext, AAD)
    except InvalidTag as exc:
        raise KeyEscrowError("wrong passphrase or tampered key escrow file") from exc
    if len(key) != 32:
        raise KeyEscrowError("escrowed key is not 32 bytes")
    expected = payload.get("fingerprint")
    if expected and expected != key_fingerprint(key):
        raise KeyEscrowError("key fingerprint mismatch")
    return key
