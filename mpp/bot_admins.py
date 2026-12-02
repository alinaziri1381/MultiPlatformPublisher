"""Extra manager IDs for one bot's menu.

The owner IDs in ``config.telegram.admin_ids`` are always managers of every
bot. This module stores the *additional* numeric Telegram IDs the owner adds
for one bot account, so a client's bot can have its own small admin team
without giving them the global owner panel.
"""

from __future__ import annotations

from typing import Any

from .database.models import BotAdmin


class BotAdminError(ValueError):
    """Owner-facing validation error."""


class BotMenuAdminService:
    def __init__(self, db, state=None) -> None:
        self.db = db
        self.state = state

    def _audit(self, action: str, account_id: int,
               detail: dict[str, Any] | None = None,
               actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "bot", account_id, detail or {})

    def list_ids(self, account_id: int | None) -> list[str]:
        if not account_id:
            return []
        with self.db.session() as session:
            rows = (
                session.query(BotAdmin)
                .filter(BotAdmin.account_id == int(account_id))
                .order_by(BotAdmin.id)
                .all()
            )
            return [row.telegram_user_id for row in rows]

    def add(self, account_id: int, telegram_user_id: str, *,
            actor: str = "manager") -> dict[str, Any]:
        value = str(telegram_user_id or "").strip()
        if not value.isdigit() or len(value) > 32:
            raise BotAdminError("شناسهٔ عددی تلگرام مدیر معتبر نیست")
        with self.db.session() as session:
            exists = (
                session.query(BotAdmin)
                .filter(
                    BotAdmin.account_id == int(account_id),
                    BotAdmin.telegram_user_id == value,
                )
                .first()
            )
            if exists is None:
                session.add(
                    BotAdmin(
                        account_id=int(account_id),
                        telegram_user_id=value,
                        added_by=str(actor)[:64],
                    )
                )
                session.commit()
        self._audit("bot_admin_added", int(account_id),
                    {"telegram_user_id": value}, actor=actor)
        return {"account_id": int(account_id), "telegram_user_id": value}

    def remove(self, account_id: int, telegram_user_id: str, *,
               actor: str = "manager") -> bool:
        value = str(telegram_user_id or "").strip()
        with self.db.session() as session:
            row = (
                session.query(BotAdmin)
                .filter(
                    BotAdmin.account_id == int(account_id),
                    BotAdmin.telegram_user_id == value,
                )
                .first()
            )
            if row is None:
                return False
            session.delete(row)
            session.commit()
        self._audit("bot_admin_removed", int(account_id),
                    {"telegram_user_id": value}, actor=actor)
        return True
