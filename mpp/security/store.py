from __future__ import annotations

import json
import logging
from typing import Any


from ..database.models import Bot, PlatformConnection
from .crypto import CryptoBox

log = logging.getLogger(__name__)


class CredentialStore:
    """Encrypts platform credentials at rest (AES-256-GCM, DPAPI-protected key)."""

    def __init__(self, db, crypto: CryptoBox) -> None:
        self.db = db
        self.crypto = crypto

    def _aad(self, account_id: int) -> bytes:
        return f"bot:{account_id}".encode("utf-8")

    def set_bot_token(self, account_id: int, username: str, token: str) -> None:
        if not token:
            raise ValueError("token must not be empty")
        ciphertext = self.crypto.encrypt_text(token, aad=self._aad(account_id))
        with self.db.session() as session:
            bot = session.query(Bot).filter(Bot.account_id == account_id).first()
            if bot is None:
                session.add(
                    Bot(
                        account_id=account_id,
                        username=username,
                        token_ciphertext=ciphertext,
                    )
                )
            else:
                bot.username = username
                bot.token_ciphertext = ciphertext
            session.commit()

    def get_bot_token(self, account_id: int) -> str | None:
        with self.db.session() as session:
            bot = session.query(Bot).filter(Bot.account_id == account_id).first()
            if bot is None or not bot.token_ciphertext:
                return None
            return self.crypto.decrypt_text(
                bytes(bot.token_ciphertext), aad=self._aad(account_id)
            )

    def get_any_bot_token(self) -> tuple[int, str] | None:
        with self.db.session() as session:
            bot = (
                session.query(Bot)
                .filter(Bot.token_ciphertext.is_not(None))
                .order_by(Bot.id)
                .first()
            )
            if bot is None or not bot.token_ciphertext:
                return None
            account_id = int(bot.account_id)
            ciphertext = bytes(bot.token_ciphertext)
        token = self.crypto.decrypt_text(ciphertext, aad=self._aad(account_id))
        return account_id, token

    def delete_bot_token(self, account_id: int) -> bool:
        with self.db.session() as session:
            bot = session.query(Bot).filter(Bot.account_id == account_id).first()
            if bot is None:
                return False
            session.delete(bot)
            session.commit()
            return True

    def has_bot_token(self, account_id: int) -> bool:
        with self.db.session() as session:
            bot = session.query(Bot).filter(Bot.account_id == account_id).first()
            return bool(bot is not None and bot.token_ciphertext)

    def has_platform_credential(self, account_id: int, platform: str) -> bool:
        with self.db.session() as session:
            conn = (
                session.query(PlatformConnection)
                .filter(
                    PlatformConnection.account_id == account_id,
                    PlatformConnection.platform == platform,
                    PlatformConnection.status == "active",
                )
                .first()
            )
            return bool(conn is not None and conn.credentials_ciphertext)

    def all_stored_secrets(self) -> list[str]:
        """Decrypted secrets for log redaction only; never printed by callers."""
        secrets: list[str] = []
        with self.db.session() as session:
            bot_refs = [
                (int(row.account_id), bytes(row.token_ciphertext))
                for row in session.query(Bot).filter(Bot.token_ciphertext.is_not(None)).all()
                if row.token_ciphertext
            ]
            conn_refs = [
                (
                    int(row.account_id),
                    str(row.platform),
                    bytes(row.credentials_ciphertext),
                )
                for row in session.query(PlatformConnection)
                .filter(PlatformConnection.credentials_ciphertext.is_not(None))
                .all()
                if row.credentials_ciphertext
            ]
        for account_id, ciphertext in bot_refs:
            try:
                secrets.append(self.crypto.decrypt_text(ciphertext, aad=self._aad(account_id)))
            except Exception:  # noqa: BLE001 - a broken row must not block startup
                log.debug("bot token %s is not decryptable", account_id, exc_info=True)
                continue
        for account_id, platform, ciphertext in conn_refs:
            try:
                secrets.append(
                    self.crypto.decrypt_text(
                        ciphertext, aad=self._conn_aad(account_id, platform)
                    )
                )
            except Exception:  # noqa: BLE001
                log.debug(
                    "credential %s/%s is not decryptable", account_id, platform,
                    exc_info=True,
                )
                continue
        return [s for s in secrets if s]

    def delete_platform_credential(self, account_id: int, platform: str = "telegram") -> bool:
        """Remove ONLY this session; bot tokens and other platforms stay intact."""
        with self.db.session() as session:
            conn = (
                session.query(PlatformConnection)
                .filter(
                    PlatformConnection.account_id == account_id,
                    PlatformConnection.platform == platform,
                )
                .first()
            )
            if conn is None:
                return False
            session.delete(conn)
            session.commit()
            return True

    # ------------------------------------------------- platform_connections

    @staticmethod
    def _conn_aad(account_id: int, platform: str) -> bytes:
        return f"conn:{platform}:{account_id}".encode("utf-8")

    def set_platform_credential(
        self,
        account_id: int,
        platform: str,
        secret: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not secret:
            raise ValueError("secret must not be empty")
        aad = self._conn_aad(account_id, platform)
        ciphertext = self.crypto.encrypt_text(secret, aad=aad)
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self.db.session() as session:
            conn = (
                session.query(PlatformConnection)
                .filter(
                    PlatformConnection.account_id == account_id,
                    PlatformConnection.platform == platform,
                )
                .first()
            )
            if conn is None:
                session.add(
                    PlatformConnection(
                        account_id=account_id,
                        platform=platform,
                        credentials_ciphertext=ciphertext,
                        metadata_json=meta_json,
                        status="active",
                    )
                )
            else:
                conn.credentials_ciphertext = ciphertext
                conn.metadata_json = meta_json
                conn.status = "active"
            session.commit()

    def get_platform_credential(self, account_id: int, platform: str) -> str | None:
        aad = self._conn_aad(account_id, platform)
        with self.db.session() as session:
            conn = (
                session.query(PlatformConnection)
                .filter(
                    PlatformConnection.account_id == account_id,
                    PlatformConnection.platform == platform,
                    PlatformConnection.status == "active",
                )
                .first()
            )
            if conn is None or not conn.credentials_ciphertext:
                return None
            ciphertext = bytes(conn.credentials_ciphertext)
        return self.crypto.decrypt_text(ciphertext, aad=aad)

    def get_any_platform_credential(self, platform: str) -> tuple[int, str] | None:
        with self.db.session() as session:
            conn = (
                session.query(PlatformConnection)
                .filter(
                    PlatformConnection.platform == platform,
                    PlatformConnection.status == "active",
                )
                .order_by(PlatformConnection.id)
                .first()
            )
            if conn is None or not conn.credentials_ciphertext:
                return None
            account_id = int(conn.account_id)
            ciphertext = bytes(conn.credentials_ciphertext)
        secret = self.crypto.decrypt_text(ciphertext, aad=self._conn_aad(account_id, platform))
        return account_id, secret
