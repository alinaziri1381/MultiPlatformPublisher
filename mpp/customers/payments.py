"""Self-service sales: signup, card-to-card settings and payment receipts.

The first ``/start`` of an unknown Telegram user creates a ``Customer`` with
status ``pending_payment`` (the engine gate never sends for a non-active
customer) and shows the active plans.  The receipt picture is stored as a
``pending`` ``PaymentReceipt`` and only an owner decision (approve/reject)
moves it; approval applies the plan and hands the customer to the onboarding
gate (two bots + mandatory channel).

Settings live in the ``settings`` table under ``payment.settings`` so the bot
panel and the CLI edit the same values.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from ..database.clock import utcnow
from ..database.models import (
    Customer,
    PaymentReceipt,
    Setting,
    SubscriberOnboarding,
)
from .gate import daily_key

log = logging.getLogger(__name__)

PAYMENT_SETTINGS_KEY = "payment.settings"

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
from ..fa_labels import PAYMENT_STATUS_FA

STATUS_FA = PAYMENT_STATUS_FA
STATUS_PENDING_PAYMENT = "pending_payment"

_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class PaymentError(ValueError):
    """Owner/customer-facing validation error (Persian message)."""


class ReceiptPending(PaymentError):
    """A customer already has a receipt waiting for the owner."""


def _clean(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def normalize_card_number(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or "").translate(_PERSIAN_DIGITS))
    if not digits:
        return ""
    if not 12 <= len(digits) <= 19:
        raise PaymentError("شمارهٔ کارت باید بین ۱۲ تا ۱۹ رقم باشد")
    return digits


def format_card_number(value: str) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 16:
        return " ".join(digits[index:index + 4] for index in range(0, 16, 4))
    return digits


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""


class PaymentService:
    def __init__(self, app) -> None:
        self.app = app
        self.db = app.db
        self.customers = app.customers
        self.plans = app.plans
        self.state = app.state
        self.clock = utcnow

    # ------------------------------------------------------------------ utils

    def _audit(self, action: str, target: str | int,
               detail: dict[str, Any] | None = None, actor: str = "manager") -> None:
        if self.state is None:
            return
        try:
            self.state.audit(actor, action, "payment", target, detail or {})
        except Exception:
            log.warning("payment audit %s failed", action, exc_info=True)

    def _setting_get(self, key: str, default: Any = None) -> Any:
        with self.db.session() as session:
            row = session.get(Setting, key)
            if row is None:
                return default
            try:
                return json.loads(row.value_json)
            except (TypeError, ValueError):
                return default

    def _setting_set(self, key: str, value: Any) -> None:
        with self.db.session() as session:
            row = session.get(Setting, key)
            payload = json.dumps(value, ensure_ascii=False)
            if row is None:
                session.add(Setting(key=key, value_json=payload))
            else:
                row.value_json = payload
                row.updated_at = self.clock()
            session.commit()

    # --------------------------------------------------------------- settings

    def settings(self) -> dict[str, Any]:
        raw = self._setting_get(PAYMENT_SETTINGS_KEY, {}) or {}
        card = str(raw.get("card_number") or "")
        return {
            "card_number": card,
            "card_number_fa": format_card_number(card),
            "card_owner": str(raw.get("card_owner") or ""),
            "instructions": str(raw.get("instructions") or ""),
            "configured": bool(card),
            "updated_at": str(raw.get("updated_at") or ""),
        }

    def save_settings(
        self,
        *,
        card_number: str,
        card_owner: str,
        instructions: str = "",
        actor: str = "manager",
    ) -> dict[str, Any]:
        card = normalize_card_number(card_number)
        if not card:
            raise PaymentError("شمارهٔ کارت نمی‌تواند خالی باشد")
        owner = _clean(card_owner, 128)
        if not owner:
            raise PaymentError("نام صاحب حساب نمی‌تواند خالی باشد")
        previous = self.settings()
        value = {
            "card_number": card,
            "card_owner": owner,
            "instructions": _clean(instructions, 1024),
            "updated_at": self.clock().isoformat(),
        }
        self._setting_set(PAYMENT_SETTINGS_KEY, value)
        self._audit(
            "payment_settings_saved", "settings",
            {
                "previous": {
                    "card_number": previous.get("card_number", ""),
                    "card_owner": previous.get("card_owner", ""),
                },
                "now": {"card_number": card, "card_owner": owner},
            },
            actor=actor,
        )
        return self.settings()

    # ---------------------------------------------------------------- signup

    def ensure_customer(
        self,
        telegram_user_id: Any,
        *,
        username: str = "",
        full_name: str = "",
        phone_number: str = "",
    ) -> dict[str, Any]:
        """Return the customer of this Telegram id, creating it on first use."""
        value = str(telegram_user_id or "").strip()
        if not value.isdigit():
            raise PaymentError("شناسهٔ عددی تلگرام لازم است")
        username = _clean(username, 128).lstrip("@")
        full_name = _clean(full_name, 256)
        phone_number = _clean(phone_number, 32)
        created = False
        with self.db.session() as session:
            customer = (
                session.query(Customer)
                .filter(Customer.telegram_user_id == value)
                .first()
            )
            if customer is None:
                code = f"tg-{value}"
                if session.query(Customer).filter(Customer.code == code).first() is not None:
                    code = f"tg-{value}-{int(self.clock().timestamp())}"
                customer = Customer(
                    code=code,
                    display_name=full_name or (f"@{username}" if username else f"کاربر {value}"),
                    status=STATUS_PENDING_PAYMENT,
                    balance=0,
                    quota_limit=0,
                    quota_used=0,
                    period_start=self.clock(),
                    period_days=30,
                    daily_limit=0,
                    daily_used=0,
                    daily_reset_on=daily_key(self.clock()),
                    telegram_user_id=value,
                    telegram_username=username,
                    phone_number=phone_number or None,
                    onboarding_required=True,
                    onboarding_state="incomplete",
                )
                session.add(customer)
                session.flush()
                if (
                    session.query(SubscriberOnboarding)
                    .filter(SubscriberOnboarding.customer_id == customer.id)
                    .first()
                    is None
                ):
                    session.add(
                        SubscriberOnboarding(customer_id=customer.id, telegram_user_id=value)
                    )
                created = True
            else:
                if username and customer.telegram_username != username:
                    customer.telegram_username = username
                if phone_number and customer.phone_number != phone_number:
                    customer.phone_number = phone_number
                # Never overwrite an owner-chosen alias; replace only a missing
                # or generated placeholder with the real Telegram name.
                current = (customer.display_name or "").strip()
                placeholder = (
                    not current
                    or current.startswith("@")
                    or current == f"کاربر {value}"
                    or current.isdigit()
                )
                if full_name and placeholder:
                    customer.display_name = full_name
            customer_id = int(customer.id)
            session.commit()
        if created:
            self._audit(
                "customer_self_registered", customer_id,
                {"telegram_user_id": value, "username": username},
                actor=f"customer:{value}",
            )
        return self.customers.get_customer(customer_id) or {}

    def find_customer(self, telegram_user_id: Any) -> dict[str, Any] | None:
        """The customer of this Telegram id, or None. Never creates one.

        Routing a /start decides which screen to open; that decision must not
        register a stranger as a pending customer just to read who they are.
        """
        value = str(telegram_user_id or "").strip()
        if not value.isdigit():
            return None
        with self.db.session() as session:
            row = (
                session.query(Customer)
                .filter(Customer.telegram_user_id == value)
                .first()
            )
            customer_id = int(row.id) if row is not None else 0
        return self.customers.get_customer(customer_id) if customer_id else None

    # -------------------------------------------------------------- receipts

    def receipt(self, receipt_id: int) -> dict[str, Any] | None:
        with self.db.session() as session:
            row = session.get(PaymentReceipt, int(receipt_id))
            return self._row(row) if row is not None else None

    def pending_for_customer(self, customer_id: int) -> dict[str, Any] | None:
        with self.db.session() as session:
            row = (
                session.query(PaymentReceipt)
                .filter(
                    PaymentReceipt.customer_id == int(customer_id),
                    PaymentReceipt.status == STATUS_PENDING,
                )
                .order_by(PaymentReceipt.id.desc())
                .first()
            )
            return self._row(row) if row is not None else None

    def create_receipt(
        self,
        customer_id: int,
        plan_code: str,
        amount_toman: int,
        *,
        file_id: str,
        file_unique_id: str = "",
        file_path: str = "",
        chat_id: Any = "",
        message_id: Any = "",
        telegram_user_id: str = "",
        telegram_username: str = "",
        full_name: str = "",
        actor: str = "",
        source_account_id: int | None = None,
    ) -> dict[str, Any]:
        """Record one receipt as ``pending``; refuse while another is waiting."""
        if not str(file_id or "").strip():
            raise PaymentError("شناسهٔ فایل رسید خالی است")
        plan = self.plans.get(plan_code)
        if plan is None:
            raise PaymentError("پلن انتخاب‌شده پیدا نشد")
        pending_error = ReceiptPending(
            "یک رسید از شما در صف بررسی است؛ تا تعیین وضعیت آن، "
            "رسید جدید ارسال نکنید."
        )
        try:
            with self.db.session() as session:
                customer = session.get(Customer, int(customer_id))
                if customer is None:
                    raise PaymentError("مشتری پیدا نشد")
                waiting = (
                    session.query(PaymentReceipt)
                    .filter(
                        PaymentReceipt.customer_id == int(customer_id),
                        PaymentReceipt.status == STATUS_PENDING,
                    )
                    .first()
                )
                if waiting is not None:
                    raise pending_error
                row = PaymentReceipt(
                    customer_id=int(customer_id),
                    plan_code=str(plan["code"]),
                    plan_name=str(plan.get("name") or plan["code"]),
                    amount_toman=int(amount_toman or plan.get("price_toman") or 0),
                    status=STATUS_PENDING,
                    telegram_user_id=str(telegram_user_id or customer.telegram_user_id or ""),
                    telegram_username=str(telegram_username or customer.telegram_username or ""),
                    full_name=str(full_name or customer.display_name or ""),
                    file_id=str(file_id)[:512],
                    file_unique_id=str(file_unique_id or "")[:128],
                    file_path=str(file_path or ""),
                    chat_id=str(chat_id or ""),
                    message_id=str(message_id or ""),
                    source_account_id=(
                        int(source_account_id) if source_account_id else None
                    ),
                    submitted_at=self.clock(),
                )
                session.add(row)
                session.flush()
                receipt_id = int(row.id)
                data = self._row(row)
                session.commit()
        except IntegrityError as exc:
            # The partial unique index caught a concurrent duplicate: the sale
            # is safe to retry once the pending receipt is decided.
            raise pending_error from exc
        self._audit(
            "payment_receipt_submitted", receipt_id,
            {
                "customer_id": int(customer_id),
                "plan_code": plan["code"],
                "amount_toman": data["amount_toman"],
            },
            actor=actor or f"customer:{telegram_user_id or customer_id}",
        )
        return data

    def mark_admin_message(
        self, receipt_id: int, admin_chat_id: Any, admin_message_id: Any
    ) -> None:
        with self.db.session() as session:
            row = session.get(PaymentReceipt, int(receipt_id))
            if row is None:
                return
            row.admin_chat_id = str(admin_chat_id or "")
            row.admin_message_id = str(admin_message_id or "")
            session.commit()

    def pending_receipts(self, limit: int = 12) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = (
                session.query(PaymentReceipt)
                .filter(PaymentReceipt.status == STATUS_PENDING)
                .order_by(PaymentReceipt.id.asc())
                .limit(max(1, int(limit)))
                .all()
            )
            return [self._row(row) for row in rows]

    def pending_count(self) -> int:
        with self.db.session() as session:
            return int(
                session.query(PaymentReceipt)
                .filter(PaymentReceipt.status == STATUS_PENDING)
                .count()
            )

    def recent_receipts(self, limit: int = 12) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = (
                session.query(PaymentReceipt)
                .order_by(PaymentReceipt.id.desc())
                .limit(max(1, int(limit)))
                .all()
            )
            return [self._row(row) for row in rows]

    # -------------------------------------------------------------- decision

    def decide(
        self, receipt_id: int, *, approve: bool, actor: str = "manager",
        note: str = "",
    ) -> dict[str, Any]:
        """Approve/reject once. A second decision changes nothing."""
        with self.db.session() as session:
            row = session.get(PaymentReceipt, int(receipt_id))
            if row is None:
                raise PaymentError("رسید پیدا نشد")
            if row.status != STATUS_PENDING:
                return {"changed": False, "status": row.status, "receipt": self._row(row)}
            row.status = STATUS_APPROVED if approve else STATUS_REJECTED
            row.decided_at = self.clock()
            row.decided_by = str(actor or "")[:64]
            row.decision_note = _clean(note, 512)
            data = self._row(row)
            session.commit()

        self._audit(
            "payment_receipt_approved" if approve else "payment_receipt_rejected",
            int(receipt_id),
            {
                "customer_id": data["customer_id"],
                "plan_code": data["plan_code"],
                "amount_toman": data["amount_toman"],
                "actor": actor,
            },
            actor=actor,
        )
        if approve:
            data["activation"] = self._activate(data)
        return {"changed": True, "status": data["status"], "receipt": data}

    def _activate(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """Apply the paid plan and open the onboarding gate for the customer."""
        customer_id = int(receipt["customer_id"])
        plan_code = str(receipt.get("plan_code") or "")
        plan = self.plans.get(plan_code) if plan_code else None
        result: dict[str, Any] = {"plan_code": plan_code, "applied": False}
        if plan is not None:
            try:
                self.customers.change_subscription_plan(
                    customer_id, plan_code, actor="payment"
                )
            except Exception:
                log.warning("could not switch customer %s to plan %s", customer_id, plan_code, exc_info=True)
            days = int(plan.get("duration_days") or 0)
            if days:
                try:
                    self.customers.extend_subscription(customer_id, days, actor="payment")
                except Exception:
                    log.warning("could not extend customer %s", customer_id, exc_info=True)
            if int(plan.get("daily_quota") or 0) > 0:
                try:
                    self.customers.set_daily_quota(
                        customer_id, int(plan["daily_quota"]), actor="payment"
                    )
                except Exception:
                    log.warning("could not apply the daily quota to customer %s", customer_id, exc_info=True)
            result["applied"] = True
        with self.db.session() as session:
            customer = session.get(Customer, customer_id)
            if customer is not None:
                customer.status = "active"
                # Approval unlocks the next step; the engine gate still waits
                # for two bots, the channel and consent.
                customer.onboarding_required = True
                if str(customer.onboarding_state or "") not in {"verified", "incomplete"}:
                    customer.onboarding_state = "incomplete"
                session.commit()
        self._audit(
            "customer_payment_activated", customer_id,
            {
                "receipt_id": receipt["id"],
                "plan_code": plan_code,
                "amount_toman": receipt["amount_toman"],
            },
            actor="payment",
        )
        return result

    # ------------------------------------------------------------------ view

    @staticmethod
    def _row(row: PaymentReceipt) -> dict[str, Any]:
        return {
            "id": int(row.id),
            "customer_id": int(row.customer_id),
            "plan_code": row.plan_code or "",
            "plan_name": row.plan_name or row.plan_code or "",
            "amount_toman": int(row.amount_toman or 0),
            "status": row.status,
            "status_fa": STATUS_FA.get(row.status, row.status),
            "telegram_user_id": row.telegram_user_id or "",
            "telegram_username": row.telegram_username or "",
            "full_name": row.full_name or "",
            "file_id": row.file_id or "",
            "file_unique_id": row.file_unique_id or "",
            "file_path": row.file_path or "",
            "chat_id": row.chat_id or "",
            "message_id": row.message_id or "",
            "source_account_id": int(row.source_account_id or 0),
            "admin_chat_id": row.admin_chat_id or "",
            "admin_message_id": row.admin_message_id or "",
            "submitted_at": row.submitted_at,
            "submitted_at_iso": _iso(row.submitted_at),
            "decided_at": row.decided_at,
            "decided_at_iso": _iso(row.decided_at),
            "decided_by": row.decided_by or "",
            "decision_note": row.decision_note or "",
            "created_at": row.created_at,
        }
