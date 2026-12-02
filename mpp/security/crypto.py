from __future__ import annotations

import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .dpapi import DPAPIUnavailable, is_windows, protect, unprotect

log = logging.getLogger(__name__)


class CryptoError(RuntimeError):
    pass


class CryptoBox:
    """AES-256-GCM with a random 96-bit nonce prefixed to the ciphertext."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256-GCM requires a 32-byte key")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: bytes, aad: bytes | None = None) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._aead.encrypt(nonce, plaintext, aad)

    def decrypt(self, blob: bytes, aad: bytes | None = None) -> bytes:
        if len(blob) < 13:
            raise CryptoError("ciphertext too short")
        nonce, ciphertext = blob[:12], blob[12:]
        try:
            return self._aead.decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise CryptoError("authentication failed") from exc

    def encrypt_text(self, text: str, aad: bytes | None = None) -> bytes:
        return self.encrypt(text.encode("utf-8"), aad)

    def decrypt_text(self, blob: bytes, aad: bytes | None = None) -> str:
        return self.decrypt(blob, aad).decode("utf-8")


class MasterKeyManager:
    """Load or create the master key.

    Windows: the key is protected with DPAPI (per-user, per-machine).
    Other OSes: plaintext fallback is allowed only when explicitly enabled
    (development). An environment variable MPP_MASTER_KEY (hex) overrides
    everything for tests and CI.
    """

    def __init__(self, path: Path, allow_plaintext_fallback: bool = False) -> None:
        self.path = path
        self.allow_plaintext_fallback = allow_plaintext_fallback

    @staticmethod
    def _env_key() -> tuple[bytes, str] | None:
        env_key = os.environ.get("MPP_MASTER_KEY", "").strip()
        if not env_key:
            return None
        try:
            key = bytes.fromhex(env_key)
        except ValueError as exc:
            raise CryptoError("MPP_MASTER_KEY must be hex") from exc
        if len(key) != 32:
            raise CryptoError("MPP_MASTER_KEY must decode to 32 bytes")
        return key, "env"

    def load_existing(self) -> tuple[bytes, str]:
        """Load the current key; never create a new one (used by key escrow)."""
        env = self._env_key()
        if env is not None:
            return env
        if not self.path.exists():
            raise CryptoError(f"master key not found: {self.path}")
        blob = self.path.read_bytes()
        if is_windows():
            try:
                key = unprotect(blob)
            except Exception as exc:
                # A key written before DPAPI protection (older build or another
                # OS) is exactly 32 raw bytes. Accepting it here is safe: it is
                # already readable by this user, and ``ensure_protected``
                # re-wraps it with DPAPI immediately afterwards.
                if len(blob) == 32:
                    log.warning(
                        "master key is not DPAPI-protected (%s); it will be "
                        "re-wrapped on this start",
                        exc,
                    )
                    return blob, "plaintext"
                raise CryptoError(f"cannot unprotect master key with DPAPI: {exc}") from exc
            if len(key) != 32:
                raise CryptoError("master key file is not 32 bytes")
            return key, "dpapi"
        if self.allow_plaintext_fallback:
            if len(blob) != 32:
                raise CryptoError("master key file is not 32 bytes")
            return blob, "plaintext"
        raise CryptoError(
            "master key is stored in plaintext and plaintext fallback is disabled; "
            "run on Windows or set security.allow_plaintext_fallback=true"
        )

    def write_key(self, key: bytes) -> str:
        """Atomically write a 32-byte key; returns the protection source."""
        if len(key) != 32:
            raise CryptoError("master key must be 32 bytes")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if is_windows():
            blob, source = protect(key), "dpapi"
        elif self.allow_plaintext_fallback:
            blob, source = key, "plaintext"
        else:
            raise CryptoError(
                "DPAPI is unavailable on this OS and plaintext fallback is disabled"
            )
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(blob)
        try:
            tmp.chmod(0o600)
        except OSError:  # Windows has no POSIX mode; the parent is already private
            pass
        os.replace(tmp, self.path)
        return source

    def ensure_protected(
        self, backup_dir: Path | None = None
    ) -> tuple[bytes, str]:
        """Re-wrap a plaintext master key with DPAPI, keeping a backup.

        The key bytes never change, so every credential encrypted with the
        current key stays readable. Returns ``(key, source)``.
        """
        key, source = self.load_or_create()
        if source != "plaintext" or not is_windows():
            return key, source
        backup: Path | None = None
        if backup_dir is not None and self.path.exists():
            try:
                backup_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                backup = backup_dir / f"{self.path.name}.pre-dpapi-{stamp}.bak"
                shutil.copy2(self.path, backup)
            except OSError as exc:  # pragma: no cover - disk/permission issue
                log.warning("could not back up the plaintext master key: %s", exc)
                backup = None
        new_source = self.write_key(key)
        log.warning(
            "master key re-wrapped with DPAPI%s",
            f" (backup: {backup})" if backup else " (no backup could be written)",
        )
        return key, new_source

    def load_or_create(self) -> tuple[bytes, str]:
        env = self._env_key()
        if env is not None:
            return env
        if self.path.exists():
            return self.load_existing()

        key = os.urandom(32)
        source = self.write_key(key)
        return key, source


__all__ = ["CryptoBox", "CryptoError", "DPAPIUnavailable", "MasterKeyManager"]
