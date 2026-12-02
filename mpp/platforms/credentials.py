"""Owner-managed Telegram API ID / API Hash pairs.

A personal-account session needs one of these pairs; the project keeps many so
the owner can rotate accounts without touching the source or the config file.
The hash is encrypted (AES-GCM via ``CryptoBox``) and only a base64 ciphertext
is stored in ``api_credentials.api_hash_secret_ref``; no screen, log line or API
response ever contains it again — listings expose a mask and the hash length.
"""

from __future__ import annotations

import base64
from typing import Any

from ..database.models import Account, ApiCredential
from ..security.crypto import CryptoError

MASK = "••••••••"


class CredentialError(ValueError):
    """Owner-facing validation error (shown in Persian in the panel)."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


class ApiCredentialService:
    def __init__(self, db, crypto, state=None) -> None:
        self.db = db
        self.crypto = crypto
        self.state = state

    # ------------------------------------------------------------------ utils

    def _aad(self, label: str) -> bytes:
        return f"apicred:{label}".encode()

    def _audit(self, action: str, target: Any, detail: dict[str, Any] | None = None,
               actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "api_credential", target, detail or {})

    @staticmethod
    def _check(label: str, api_id: int, api_hash: str) -> tuple[str, int, str]:
        label = (label or "").strip()
        if not label:
            raise CredentialError("برچسب اعتبارنامه نمی‌تواند خالی باشد")
        if len(label) > 128:
            raise CredentialError("برچسب اعتبارنامه بیش از ۱۲۸ نویسه است")
        try:
            api_id = int(api_id)
        except (TypeError, ValueError):
            raise CredentialError("api_id باید عدد باشد") from None
        if api_id <= 0:
            raise CredentialError("api_id باید بزرگ‌تر از صفر باشد")
        api_hash = (api_hash or "").strip()
        if len(api_hash) < 16:
            raise CredentialError("api_hash کوتاه‌تر از حد معتبر است")
        return label, api_id, api_hash

    def _row(self, credential: ApiCredential) -> dict[str, Any]:
        return {
            "id": int(credential.id),
            "label": credential.label,
            "api_id": int(credential.api_id),
            "api_hash_masked": MASK,
            "enabled": bool(credential.enabled),
            "has_secret": bool(credential.api_hash_secret_ref),
            "created_at": credential.created_at,
        }

    # ------------------------------------------------------------------ reads

    def list_credentials(self) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = session.query(ApiCredential).order_by(ApiCredential.id).all()
            return [self._row(row) for row in rows]

    def default(self) -> dict[str, Any] | None:
        """The first enabled pair: used when a login screen supplies no API id."""
        with self.db.session() as session:
            row = (
                session.query(ApiCredential)
                .filter(ApiCredential.enabled.is_(True))
                .order_by(ApiCredential.id)
                .first()
            )
            return self._row(row) if row is not None else None

    def default_secret(self) -> tuple[int, str] | None:
        row = self.default()
        if row is None:
            return None
        try:
            return self.secret(int(row["id"]))
        except CredentialError:
            return None

    def get(self, credential_id: int) -> dict[str, Any] | None:
        with self.db.session() as session:
            row = session.get(ApiCredential, int(credential_id))
            return self._row(row) if row is not None else None

    def secret(self, credential_id: int) -> tuple[int, str]:
        """(api_id, api_hash) for internal use only — never returned to a client."""
        with self.db.session() as session:
            row = session.get(ApiCredential, int(credential_id))
            if row is None or not row.enabled:
                raise CredentialError("اعتبارنامهٔ انتخاب‌شده پیدا نشد یا غیرفعال است")
            try:
                api_hash = self.crypto.decrypt_text(
                    _unb64(row.api_hash_secret_ref), aad=self._aad(row.label)
                )
            except (CryptoError, ValueError) as exc:
                raise CredentialError("رمزگشایی api_hash ممکن نشد") from exc
            return int(row.api_id), api_hash

    def sessions_using(self, credential_id: int) -> int:
        with self.db.session() as session:
            return (
                session.query(Account)
                .filter(Account.api_credential_id == int(credential_id))
                .count()
            )

    # ----------------------------------------------------------------- writes

    def add(self, label: str, api_id: int, api_hash: str, *,
            actor: str = "manager") -> dict[str, Any]:
        label, api_id, api_hash = self._check(label, api_id, api_hash)
        ciphertext = _b64(self.crypto.encrypt_text(api_hash, aad=self._aad(label)))
        with self.db.session() as session:
            if session.query(ApiCredential).filter(ApiCredential.label == label).first():
                raise CredentialError(f"اعتبارنامه‌ای با برچسب «{label}» وجود دارد")
            credential = ApiCredential(
                label=label,
                api_id=api_id,
                api_hash_secret_ref=ciphertext,
                enabled=True,
            )
            session.add(credential)
            session.flush()
            row = self._row(credential)
            session.commit()
        self._audit("api_credential_added", row["id"], {"label": label, "api_id": api_id},
                    actor=actor)
        return row

    def update(self, credential_id: int, *, label: str | None = None,
               api_id: int | None = None, api_hash: str | None = None,
               enabled: bool | None = None, actor: str = "manager") -> dict[str, Any]:
        with self.db.session() as session:
            credential = session.get(ApiCredential, int(credential_id))
            if credential is None:
                raise CredentialError("اعتبارنامه پیدا نشد")
            previous = {"label": credential.label, "api_id": int(credential.api_id),
                        "enabled": bool(credential.enabled)}
            if label is not None:
                new_label, _api_id, _hash = self._check(
                    label, api_id or credential.api_id, api_hash or "x" * 32
                )
                credential.label = new_label
            if api_id is not None:
                try:
                    credential.api_id = int(api_id)
                except (TypeError, ValueError):
                    raise CredentialError("api_id باید عدد باشد") from None
            if api_hash:
                credential.api_hash_secret_ref = _b64(
                    self.crypto.encrypt_text(api_hash.strip(), aad=self._aad(credential.label))
                )
            if enabled is not None:
                credential.enabled = bool(enabled)
            row = self._row(credential)
            session.commit()
        self._audit("api_credential_updated", credential_id,
                    {"previous": previous, "now": {"label": row["label"],
                                                   "api_id": row["api_id"],
                                                   "enabled": row["enabled"]}}, actor=actor)
        return row

    def delete(self, credential_id: int, *, actor: str = "manager") -> bool:
        used = self.sessions_using(credential_id)
        if used:
            raise CredentialError(
                f"این اعتبارنامه روی {used} سشن فعال است؛ اول آن سشن‌ها را حذف کنید"
            )
        with self.db.session() as session:
            credential = session.get(ApiCredential, int(credential_id))
            if credential is None:
                return False
            label = credential.label
            session.delete(credential)
            session.commit()
        self._audit("api_credential_deleted", credential_id, {"label": label}, actor=actor)
        return True

    def ensure_from_config(self, api_id: int, api_hash: str, label: str = "پیش‌فرض") -> int | None:
        """Import the configured pair once, so existing installs keep working."""
        if not api_id or not api_hash:
            return None
        with self.db.session() as session:
            existing = session.query(ApiCredential).filter(ApiCredential.label == label).first()
            if existing is not None:
                return int(existing.id)
        try:
            row = self.add(label, api_id, api_hash, actor="system")
        except CredentialError:
            return None
        return int(row["id"])
