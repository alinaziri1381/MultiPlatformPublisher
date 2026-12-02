"""Subscriber onboarding: two dedicated bots + mandatory channel + consent.

Product rule (one gate, no second copy)
---------------------------------------
A subscriber may only send once **all** of these are ``verified``:

1. slot 1 — a bot they created in @BotFather, checked with ``getMe``,
2. slot 2 — a second, *different* bot, also checked with ``getMe``,
3. the official channel — membership checked with ``getChatMember``,
4. explicit consent, recorded with its timestamp and actor.

The verdict is written on the customer row (``onboarding_required`` /
``onboarding_state``) and enforced by :mod:`mpp.customers.gate`, which is the
same single definition the queue claim uses. Nothing here duplicates the credit
or plan logic: activation means "the gate may open", not a new billing rule.

Fail-closed
-----------
Any network error, ``429``, ``400/403`` (the verifier bot is not an admin of
the channel) or an unparsable answer leaves the condition at
``needs_attention`` with the readable reason. It is **never** turned into
``verified``: a false "member" would give service away.

Secrets
-------
A token is only ever an input. It reaches ``BotAdminService`` (encrypted with
AES-GCM through ``CredentialStore``) and is fingerprinted with SHA-256 for
duplicate detection; every returned dict, audit detail and error message is
built without it.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_

from ..database.clock import utcnow
from ..database.models import Bot, Customer, Setting, Source, SubscriberOnboarding

log = logging.getLogger(__name__)

POLICY_KEY = "onboarding_policy"
LAST_SCAN_KEY = "onboarding_last_scan"
CONSENT_VERSION = "1.0"

STATUS_INCOMPLETE = "incomplete"
STATUS_VERIFYING = "verifying"
STATUS_VERIFIED = "verified"
STATUS_NEEDS_ATTENTION = "needs_attention"
STATUS_SUSPENDED = "suspended"
STATUSES = (
    STATUS_INCOMPLETE,
    STATUS_VERIFYING,
    STATUS_VERIFIED,
    STATUS_NEEDS_ATTENTION,
    STATUS_SUSPENDED,
)
STATUS_FA = {
    STATUS_INCOMPLETE: "تکمیل نشده",
    STATUS_VERIFYING: "در حال بررسی",
    STATUS_VERIFIED: "تأییدشده",
    STATUS_NEEDS_ATTENTION: "نیازمند اصلاح",
    STATUS_SUSPENDED: "تعلیق‌شده",
}
SLOTS = (1, 2)
# getChatMember statuses that prove membership. ``restricted`` counts only when
# Telegram says the user is still a member.
ACCEPTED_MEMBER_STATUSES = {"member", "administrator", "creator"}
DEFAULT_SCAN_INTERVAL_SECONDS = 6 * 3600

CallToken = Callable[[str, str, dict[str, Any]], dict[str, Any]]


class OnboardingError(ValueError):
    """Owner/subscriber facing validation or Telegram error (Persian)."""


def fingerprint(token: str) -> str:
    """One-way token fingerprint used only for duplicate detection."""
    return hashlib.sha256((token or "").strip().encode("utf-8")).hexdigest()


def _clean(value: Any, maximum: int) -> str:
    return str(value or "").strip()[:maximum]


def _chat_ref(value: Any, label: str) -> str:
    """A ``@username`` or numeric chat id; anything else is refused."""
    ref = _clean(value, 128)
    if ref.startswith("@") and len(ref) > 1:
        return ref
    if ref not in {"", "-"} and ref.lstrip("-").isdigit():
        return ref
    raise OnboardingError(f"نشانی {label} باید @username یا شناسهٔ عددی (-100…) باشد")


def _member_verdict(member: dict[str, Any]) -> tuple[bool, bool, str]:
    """(is_member, can_send, telegram status) from one ``getChatMember``."""
    status = str(member.get("status") or "")
    accepted = status in ACCEPTED_MEMBER_STATUSES or (
        status == "restricted" and bool(member.get("is_member"))
    )
    if "can_send_messages" in member:
        can_send = bool(member.get("can_send_messages"))
    else:
        # Channel admins report can_post_messages instead of can_send_messages.
        can_send = bool(member.get("can_post_messages", True))
    return accepted, accepted and can_send, status


def _error_text(exc: BaseException) -> str:
    """Readable, secret-free description of a Telegram/transport failure."""
    retry_after = getattr(exc, "retry_after", None)
    code = getattr(exc, "code", None)
    text = f"{type(exc).__name__}: {exc}"
    if retry_after:
        text = f"محدودیت نرخ تلگرام (429): {retry_after} ثانیه دیگر تلاش کنید — {text}"
    elif code in (400, 403):
        text = (
            "تلگرام درخواست را رد کرد (ربات بررسی‌کننده باید در کانال ادمین باشد): "
            + text
        )
    return text[:300]


class OnboardingService:
    def __init__(self, app, *, call_token: CallToken | None = None, clock=None) -> None:
        self.app = app
        self.db = app.db
        self.customers = app.customers
        self.bots = app.bots
        self.state = app.state
        self.config = app.config
        self._call_token = call_token
        self.clock = clock or utcnow

    # ------------------------------------------------------------------ utils

    def _audit(self, action: str, customer_id: int | str,
               detail: dict[str, Any] | None = None, actor: str = "manager") -> None:
        if self.state is None:
            return
        try:
            self.state.audit(actor, action, "customer", customer_id, detail or {})
        except Exception:  # noqa: BLE001 - auditing must not break onboarding
            log.warning("could not audit onboarding action %s", action)

    def _call(self, token: str, method: str, fields: dict[str, Any]) -> dict[str, Any]:
        if self._call_token is not None:
            payload = self._call_token(token, method, fields)
        else:
            payload = self._adapter_call(token, method, fields)
        if not isinstance(payload, dict):
            raise OnboardingError("پاسخ تلگرام قابل خواندن نبود")
        return payload

    def _adapter_call(self, token: str, method: str, fields: dict[str, Any]) -> dict:
        from ..platforms.telegram_bot import TelegramBotAdapter

        telegram = self.config.telegram
        proxy = getattr(self.config, "proxy", None)
        adapter = TelegramBotAdapter(
            token,
            telegram.api_base,
            proxy_url=telegram.proxy_url,
            require_proxy=bool(getattr(proxy, "enabled", False) and getattr(proxy, "required", False)),
            proxy_host=getattr(proxy, "host", ""),
            proxy_port=(
                getattr(proxy, "socks_port", 0)
                if getattr(proxy, "kind", "") == "socks5"
                else getattr(proxy, "http_port", 0)
            ),
        )
        try:
            self.app.register_secret(token)
        except Exception:  # noqa: BLE001 - redaction is best effort
            log.debug("could not register the bot token for redaction")
        return adapter._request(method, fields or {})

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

    # ----------------------------------------------------------------- policy

    def policy(self) -> dict[str, Any]:
        raw = self._setting_get(POLICY_KEY, {}) or {}
        return {
            "enabled": bool(raw.get("enabled", False)),
            "chat_ref": str(raw.get("chat_ref") or ""),
            "verifier_account_id": int(raw.get("verifier_account_id") or 0),
            "updated_at": str(raw.get("updated_at") or ""),
        }

    def set_policy(
        self,
        *,
        chat_ref: str,
        verifier_account_id: int,
        enabled: bool,
        actor: str = "manager",
    ) -> dict[str, Any]:
        chat_ref = _chat_ref(chat_ref, "کانال") if enabled else _clean(chat_ref, 128)
        if enabled and not self._bot_account_exists(int(verifier_account_id)):
            raise OnboardingError("ربات بررسی‌کننده انتخاب‌شده وجود ندارد")
        previous = self.policy()
        value = {
            "enabled": bool(enabled),
            "chat_ref": chat_ref,
            "verifier_account_id": int(verifier_account_id),
            "updated_at": self.clock().isoformat(),
        }
        self._setting_set(POLICY_KEY, value)
        self._audit(
            "onboarding_policy_set",
            "policy",
            {
                "previous": {k: previous[k] for k in ("enabled", "chat_ref", "verifier_account_id")},
                "now": {k: value[k] for k in ("enabled", "chat_ref", "verifier_account_id")},
            },
            actor=actor,
        )
        return value

    def _bot_account_exists(self, account_id: int) -> bool:
        from ..database.models import Account

        if not account_id:
            return False
        with self.db.session() as session:
            account = session.get(Account, account_id)
            return bool(account is not None and account.kind == "bot")

    # --------------------------------------------------------------- row view

    def _ensure_row(self, session, customer_id: int) -> SubscriberOnboarding:
        row = (
            session.query(SubscriberOnboarding)
            .filter(SubscriberOnboarding.customer_id == int(customer_id))
            .first()
        )
        if row is None:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            row = SubscriberOnboarding(
                customer_id=int(customer_id),
                telegram_user_id=customer.telegram_user_id or "",
            )
            session.add(row)
            session.flush()
        return row

    def _row_dict(self, row: SubscriberOnboarding, customer: Customer | None) -> dict[str, Any]:
        def slot(number: int) -> dict[str, Any]:
            status = getattr(row, f"slot{number}_status")
            verified_at = getattr(row, f"slot{number}_verified_at")
            return {
                "slot": number,
                "account_id": getattr(row, f"slot{number}_account_id"),
                "bot_user_id": getattr(row, f"slot{number}_bot_user_id"),
                "username": getattr(row, f"slot{number}_username"),
                "first_name": getattr(row, f"slot{number}_first_name"),
                "can_join_groups": bool(getattr(row, f"slot{number}_can_join_groups")),
                "can_read_all_group_messages": bool(getattr(row, f"slot{number}_can_read_all")),
                "status": status,
                "status_fa": STATUS_FA.get(status, status),
                "verified_at": _iso(verified_at),
                "last_error": getattr(row, f"slot{number}_last_error") or "",
                "has_token": bool(getattr(row, f"slot{number}_account_id")),
            }

        state = self._overall(row, customer)
        return {
            "customer_id": int(row.customer_id),
            "code": customer.code if customer is not None else "",
            "name": (customer.display_name or customer.code) if customer is not None else "",
            "customer_status": customer.status if customer is not None else "",
            "breakdown_reason": _blocked_reason(customer),
            "telegram_user_id": row.telegram_user_id or "",
            "consent": {
                "given": bool(row.consent_at),
                "at": _iso(row.consent_at),
                "actor": row.consent_actor or "",
                "version": row.consent_version or "",
            },
            "slot1": slot(1),
            "slot2": slot(2),
            "channel": {
                "status": row.channel_status,
                "status_fa": STATUS_FA.get(row.channel_status, row.channel_status),
                "checked_at": _iso(row.channel_checked_at),
                "error": row.channel_error or "",
            },
            "state": state,
            "state_fa": STATUS_FA.get(state, state),
            "activated": bool(row.activated_at),
            "activated_at": _iso(row.activated_at),
            "policy": self.policy(),
        }

    @staticmethod
    def _overall(row: SubscriberOnboarding, customer: Customer | None) -> str:
        parts = [row.slot1_status, row.slot2_status, row.channel_status]
        if customer is not None and customer.status == "suspended":
            return STATUS_SUSPENDED
        if any(part == STATUS_SUSPENDED for part in parts):
            return STATUS_SUSPENDED
        if not row.consent_at:
            return STATUS_INCOMPLETE
        if any(part == STATUS_NEEDS_ATTENTION for part in parts):
            return STATUS_NEEDS_ATTENTION
        if any(part == STATUS_VERIFYING for part in parts):
            return STATUS_VERIFYING
        if all(part == STATUS_VERIFIED for part in parts):
            return STATUS_VERIFIED
        return STATUS_INCOMPLETE

    def row(self, customer_id: int) -> dict[str, Any]:
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            row = (
                session.query(SubscriberOnboarding)
                .filter(SubscriberOnboarding.customer_id == int(customer_id))
                .first()
            )
            if row is None:
                row = self._ensure_row(session, int(customer_id))
                session.commit()
            return self._row_dict(row, customer)

    def list_rows(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = (
                session.query(SubscriberOnboarding, Customer)
                .join(Customer, SubscriberOnboarding.customer_id == Customer.id)
                .order_by(SubscriberOnboarding.id.desc())
                .limit(int(limit))
                .all()
            )
            return [self._row_dict(row, customer) for row, customer in rows]

    def summary(self) -> dict[str, Any]:
        rows = self.list_rows(limit=1000)
        counts: dict[str, int] = {status: 0 for status in STATUSES}
        for row in rows:
            counts[row["state"]] = counts.get(row["state"], 0) + 1
        return {"policy": self.policy(), "rows": rows, "counts": counts,
                "total": len(rows),
                "last_scan_at": str(self._setting_get(LAST_SCAN_KEY, "") or "")}

    # ------------------------------------------------------------ subscriber

    def set_telegram_user_id(self, customer_id: int, telegram_user_id: str, *,
                             username: str = "", actor: str = "manager") -> dict[str, Any]:
        value = _clean(telegram_user_id, 32)
        if not value.isdigit():
            raise OnboardingError("شناسهٔ عددی تلگرام مشترک لازم است")
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            clash = (
                session.query(Customer)
                .filter(Customer.telegram_user_id == value, Customer.id != customer.id)
                .first()
            )
            if clash is not None:
                raise OnboardingError("این شناسهٔ تلگرام قبلاً برای مشتری دیگری ثبت شده است")
            row = self._ensure_row(session, int(customer_id))
            if (row.telegram_user_id or "") and row.telegram_user_id != value:
                # Membership was proven for the previous id; the new one is
                # unchecked, so the channel condition goes back to incomplete.
                row.channel_status = STATUS_INCOMPLETE
                row.channel_checked_at = None
                row.channel_error = ""
            customer.telegram_user_id = value
            if username:
                customer.telegram_username = _clean(username, 128)
            row.telegram_user_id = value
            session.commit()
        self._audit("onboarding_telegram_id_set", customer_id,
                    {"telegram_user_id": value}, actor=actor)
        return self.refresh(int(customer_id), actor=actor)

    def record_consent(self, customer_id: int, *, actor: str = "manager",
                       consent: bool = True) -> dict[str, Any]:
        if not consent:
            raise OnboardingError("بدون ثبت رضایت صریح، ثبت ربات‌ها انجام نمی‌شود")
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            row = self._ensure_row(session, int(customer_id))
            row.consent_at = self.clock()
            row.consent_actor = _clean(actor, 64)
            row.consent_version = CONSENT_VERSION
            session.commit()
        self._audit("onboarding_consent", customer_id,
                    {"version": CONSENT_VERSION, "given": True}, actor=actor)
        return self.refresh(int(customer_id), actor=actor)

    # -------------------------------------------------------------------- bots

    def _get_me(self, token: str) -> dict[str, Any]:
        payload = self._call(token, "getMe", {})
        result = payload.get("result") if isinstance(payload.get("result"), dict) else None
        if not payload.get("ok") or not result:
            reason = payload.get("description") or "پاسخ getMe معتبر نبود"
            raise OnboardingError(f"توکن ربات تأیید نشد: {reason}")
        if not result.get("id"):
            raise OnboardingError("توکن ربات تأیید نشد: شناسهٔ ربات در پاسخ نبود")
        return {
            "bot_user_id": str(result.get("id")),
            "username": _clean(result.get("username"), 256),
            "first_name": _clean(result.get("first_name"), 256),
            "can_join_groups": bool(result.get("can_join_groups")),
            "can_read_all_group_messages": bool(
                result.get("can_read_all_group_messages")
            ),
        }

    def _refuse_bot(self, customer_id: int, slot: int, message: str, action: str,
                    actor: str, exc: BaseException | None = None) -> None:
        """One failure boundary: persist the reason, audit it, stay unverified."""
        self._mark_slot(customer_id, slot, STATUS_NEEDS_ATTENTION, message)
        self._audit(action, customer_id, {"slot": slot, "error": message}, actor=actor)
        raise OnboardingError(message) from exc

    def submit_bot(self, customer_id: int, slot: int, token: str, *,
                   actor: str = "manager") -> dict[str, Any]:
        """Verify a token with getMe and attach it to one of the two slots."""
        if int(slot) not in SLOTS:
            raise OnboardingError("شمارهٔ اسلات باید ۱ یا ۲ باشد")
        slot = int(slot)
        token = (token or "").strip()
        if not token or ":" not in token:
            raise OnboardingError("قالب توکن باید <id>:<secret> باشد")

        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            row = self._ensure_row(session, int(customer_id))
            if not row.consent_at:
                raise OnboardingError(
                    "اول رضایت صریح اتصال ربات‌ها را ثبت کنید؛ بدون آن ذخیره رد می‌شود"
                )
            other_slot = 2 if slot == 1 else 1
            other_bot_id = getattr(row, f"slot{other_slot}_bot_user_id") or ""
            previous_account_id = getattr(row, f"slot{slot}_account_id")
            setattr(row, f"slot{slot}_status", STATUS_VERIFYING)
            setattr(row, f"slot{slot}_last_error", "")
            session.commit()
            customer_id_int = int(row.customer_id)

        token_hash = fingerprint(token)
        try:
            me = self._get_me(token)
        except Exception as exc:  # noqa: BLE001 - stored and shown, never assumed
            self._refuse_bot(
                customer_id_int, slot, _error_text(exc),
                "onboarding_bot_failed", actor, exc,
            )

        bot_user_id = me["bot_user_id"]
        if other_bot_id and other_bot_id == bot_user_id:
            message = "این همان ربات اسلات دیگر است؛ دو ربات متمایز لازم است"
            self._mark_slot(customer_id_int, slot, STATUS_NEEDS_ATTENTION, message)
            raise OnboardingError(message)

        with self.db.session() as session:
            clash = (
                session.query(Bot)
                .filter(
                    or_(Bot.bot_user_id == bot_user_id, Bot.token_sha256 == token_hash)
                )
                .first()
            )
            if clash is not None and (
                previous_account_id is None
                or int(clash.account_id) != int(previous_account_id)
            ):
                other = (
                    session.query(SubscriberOnboarding)
                    .filter(SubscriberOnboarding.customer_id != customer_id_int)
                    .filter(
                        or_(
                            SubscriberOnboarding.slot1_bot_user_id == bot_user_id,
                            SubscriberOnboarding.slot2_bot_user_id == bot_user_id,
                            SubscriberOnboarding.slot1_account_id == clash.account_id,
                            SubscriberOnboarding.slot2_account_id == clash.account_id,
                        )
                    )
                    .first()
                )
                message = (
                    f"این ربات قبلاً برای مشترک #{other.customer_id} ثبت شده است"
                    if other is not None
                    else "این ربات قبلاً در سیستم ثبت شده است"
                )
                session.rollback()
                self._refuse_bot(
                    customer_id_int, slot, message, "onboarding_bot_refused", actor
                )

        # Replace: the previous bot of this slot is detached first so a token
        # that is being swapped out can never stay attached behind the new one.
        if previous_account_id:
            try:
                self.bots.remove(int(previous_account_id), actor=actor)
            except Exception as exc:  # noqa: BLE001 - surfaced to the owner
                self._refuse_bot(
                    customer_id_int,
                    slot,
                    "ربات قبلی این اسلات به گروه مقصد تخصیص داده شده است؛ "
                    "اول آن گروه‌ها را منتقل کنید",
                    "onboarding_bot_replace_failed",
                    actor,
                    exc,
                )
            with self.db.session() as session:
                row = self._ensure_row(session, customer_id_int)
                setattr(row, f"slot{slot}_account_id", None)
                setattr(row, f"slot{slot}_bot_user_id", "")
                session.commit()

        try:
            created = self.bots.add(
                f"sub-{customer_id_int}-bot{slot}",
                token,
                actor=actor,
                verification={
                    "ok": True,
                    "username": me["username"],
                    "id": me["bot_user_id"],
                },
            )
        except Exception as exc:  # noqa: BLE001 - Telegram/DB failure
            self._refuse_bot(
                customer_id_int, slot, _error_text(exc),
                "onboarding_bot_failed", actor, exc,
            )

        account_id = int(created["id"])
        with self.db.session() as session:
            bot = session.query(Bot).filter(Bot.account_id == account_id).first()
            if bot is not None:
                bot.bot_user_id = bot_user_id
                bot.token_sha256 = token_hash
                bot.username = me["username"] or bot.username
            row = self._ensure_row(session, customer_id_int)
            setattr(row, f"slot{slot}_account_id", account_id)
            setattr(row, f"slot{slot}_bot_user_id", bot_user_id)
            setattr(row, f"slot{slot}_username", me["username"])
            setattr(row, f"slot{slot}_first_name", me["first_name"])
            setattr(row, f"slot{slot}_can_join_groups", me["can_join_groups"])
            setattr(row, f"slot{slot}_can_read_all", me["can_read_all_group_messages"])
            setattr(row, f"slot{slot}_status", STATUS_VERIFIED)
            setattr(row, f"slot{slot}_verified_at", self.clock())
            setattr(row, f"slot{slot}_last_error", "")
            session.commit()

        self._audit(
            "onboarding_bot_verified",
            customer_id_int,
            {
                "slot": slot,
                "account_id": account_id,
                "bot_user_id": bot_user_id,
                "username": me["username"],
                "can_join_groups": me["can_join_groups"],
                "can_read_all_group_messages": me["can_read_all_group_messages"],
            },
            actor=actor,
        )
        return self.refresh(customer_id_int, actor=actor)

    def revoke_bot(self, customer_id: int, slot: int, *, actor: str = "manager") -> dict[str, Any]:
        if int(slot) not in SLOTS:
            raise OnboardingError("شمارهٔ اسلات باید ۱ یا ۲ باشد")
        slot = int(slot)
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            account_id = getattr(row, f"slot{slot}_account_id")
            if not account_id:
                raise OnboardingError("ربات این اسلات ثبت نشده است")
        removed = True
        try:
            removed = self.bots.remove(int(account_id), actor=actor)
        except Exception as exc:  # destination conflict is reported, not retried
            raise OnboardingError(
                "این ربات به گروه مقصد تخصیص دارد؛ اول تخصیص گروه‌ها را بردارید"
            ) from exc
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            setattr(row, f"slot{slot}_account_id", None)
            setattr(row, f"slot{slot}_bot_user_id", "")
            setattr(row, f"slot{slot}_username", "")
            setattr(row, f"slot{slot}_first_name", "")
            setattr(row, f"slot{slot}_can_join_groups", False)
            setattr(row, f"slot{slot}_can_read_all", False)
            setattr(row, f"slot{slot}_status", STATUS_INCOMPLETE)
            setattr(row, f"slot{slot}_verified_at", None)
            setattr(row, f"slot{slot}_last_error", "")
            session.commit()
        self._audit("onboarding_bot_revoked", customer_id,
                    {"slot": slot, "account_id": account_id, "removed": bool(removed)},
                    actor=actor)
        return self.refresh(int(customer_id), actor=actor)

    def reverify_bot(self, customer_id: int, slot: int, *,
                     actor: str = "manager") -> dict[str, Any]:
        if int(slot) not in SLOTS:
            raise OnboardingError("شمارهٔ اسلات باید ۱ یا ۲ باشد")
        slot = int(slot)
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            account_id = getattr(row, f"slot{slot}_account_id")
            expected = getattr(row, f"slot{slot}_bot_user_id")
        if not account_id:
            raise OnboardingError("برای این اسلات رباتی ثبت نشده است")
        token = self.bots.credentials.get_bot_token(int(account_id))
        if not token:
            self._refuse_bot(
                int(customer_id), slot, "توکن این ربات در دسترس نیست",
                "onboarding_bot_reverify_failed", actor,
            )
        try:
            me = self._get_me(token)
        except Exception as exc:  # noqa: BLE001 - fail closed
            self._refuse_bot(
                int(customer_id), slot, _error_text(exc),
                "onboarding_bot_reverify_failed", actor, exc,
            )
        if expected and me["bot_user_id"] != expected:
            self._refuse_bot(
                int(customer_id), slot,
                "شناسهٔ ربات با توکن ذخیره‌شده هم‌خوان نیست",
                "onboarding_bot_reverify_failed", actor,
            )
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            setattr(row, f"slot{slot}_username", me["username"])
            setattr(row, f"slot{slot}_first_name", me["first_name"])
            setattr(row, f"slot{slot}_can_join_groups", me["can_join_groups"])
            setattr(row, f"slot{slot}_can_read_all", me["can_read_all_group_messages"])
            setattr(row, f"slot{slot}_status", STATUS_VERIFIED)
            setattr(row, f"slot{slot}_verified_at", self.clock())
            setattr(row, f"slot{slot}_last_error", "")
            session.commit()
        self._audit("onboarding_bot_reverified", customer_id, {"slot": slot}, actor=actor)
        return self.refresh(int(customer_id), actor=actor)

    # ----------------------------------------------------------------- channel

    def check_channel(self, customer_id: int, *, actor: str = "manager") -> dict[str, Any]:
        """Mandatory channel membership through official ``getChatMember``."""
        policy = self.policy()
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            telegram_user_id = row.telegram_user_id or ""
            session.commit()

        if not policy["enabled"]:
            with self.db.session() as session:
                row = self._ensure_row(session, int(customer_id))
                row.channel_status = STATUS_VERIFIED
                row.channel_checked_at = self.clock()
                row.channel_error = ""
                session.commit()
            return self.refresh(int(customer_id), actor=actor)

        if not telegram_user_id:
            return self._channel_failure(
                int(customer_id), "شناسهٔ عددی تلگرام مشترک ثبت نشده است", actor
            )
        token = self.bots.credentials.get_bot_token(int(policy["verifier_account_id"]))
        if not token:
            return self._channel_failure(
                int(customer_id),
                "توکن ربات بررسی‌کننده پیدا نشد؛ در تنظیمات کانال بازبینی کنید",
                actor,
            )
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            row.channel_status = STATUS_VERIFYING
            row.channel_error = ""
            session.commit()
        try:
            payload = self._call(
                token,
                "getChatMember",
                {"chat_id": policy["chat_ref"], "user_id": int(telegram_user_id)},
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            return self._channel_failure(int(customer_id), _error_text(exc), actor)

        if not payload.get("ok"):
            reason = str(payload.get("description") or "پاسخ getChatMember ناموفق بود")
            return self._channel_failure(int(customer_id), reason[:300], actor)

        accepted, _can_send, status = _member_verdict(payload.get("result") or {})
        if not accepted:
            return self._channel_failure(
                int(customer_id),
                f"عضویت در کانال تأیید نشد (وضعیت: {status or 'نامشخص'})",
                actor,
            )

        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            row.channel_status = STATUS_VERIFIED
            row.channel_checked_at = self.clock()
            row.channel_error = ""
            session.commit()
        self._audit("onboarding_channel_verified", customer_id,
                    {"chat_ref": policy["chat_ref"], "member_status": status}, actor=actor)
        return self.refresh(int(customer_id), actor=actor)

    def _channel_failure(self, customer_id: int, message: str, actor: str) -> dict[str, Any]:
        with self.db.session() as session:
            row = self._ensure_row(session, customer_id)
            row.channel_status = STATUS_NEEDS_ATTENTION
            row.channel_checked_at = self.clock()
            row.channel_error = message[:300]
            session.commit()
        self._audit("onboarding_channel_failed", customer_id,
                    {"error": message[:300]}, actor=actor)
        return self.refresh(customer_id, actor=actor)

    def verify_channel_access(self, account_id: int, chat_ref: str) -> dict[str, Any]:
        """Prove the verifier bot itself is an admin of ``chat_ref``.

        Used before changing the mandatory channel: a channel the verifier bot
        cannot read would make every subscriber look like a non-member.
        """
        chat_ref = _chat_ref(chat_ref, "کانال")
        token = self.bots.credentials.get_bot_token(int(account_id))
        if not token:
            return {"ok": False, "error": "توکن ربات بررسی‌کننده پیدا نشد"}
        try:
            me = self._call(token, "getMe", {})
            bot_id = int((me.get("result") or {}).get("id") or 0) if me.get("ok") else 0
            if not bot_id:
                return {"ok": False, "error": "شناسهٔ ربات بررسی‌کننده خوانده نشد"}
            payload = self._call(
                token, "getChatMember", {"chat_id": chat_ref, "user_id": bot_id}
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            return {"ok": False, "error": _error_text(exc)}
        if not payload.get("ok"):
            return {
                "ok": False,
                "error": str(payload.get("description") or "getChatMember ناموفق بود")[:300],
            }
        status = str((payload.get("result") or {}).get("status") or "")
        if status not in {"administrator", "creator"}:
            return {
                "ok": False,
                "status": status,
                "error": (
                    "ربات بررسی‌کننده در کانال جدید ادمین نیست "
                    f"(وضعیت: {status or 'نامشخص'})"
                ),
            }
        return {"ok": True, "status": status, "chat_ref": chat_ref}

    def check_source_channel(self, customer_id: int, chat_ref: str, *,
                             slot: int = 1, actor: str = "manager") -> dict[str, Any]:
        """Step 4: the subscriber proves one of their bots is a source admin.

        ``getChatMember`` is called with that bot's own token and its own id:
        only ``administrator``/``creator`` is accepted, because a bot that is
        not an admin cannot receive channel posts. On success the channel is
        stored on the customer and registered as a Source row owned by that
        bot account (the forward engine keeps its existing collector).
        """
        if int(slot) not in SLOTS:
            raise OnboardingError("شمارهٔ اسلات باید ۱ یا ۲ باشد")
        slot = int(slot)
        chat_ref = _chat_ref(chat_ref, "کانال مبدأ")
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            account_id = getattr(row, f"slot{slot}_account_id")
            bot_user_id = getattr(row, f"slot{slot}_bot_user_id")
            session.commit()
        if not account_id or not bot_user_id:
            raise OnboardingError("ابتدا ربات اسلات ۱ را با getMe تأیید کنید")
        token = self.bots.credentials.get_bot_token(int(account_id))
        if not token:
            raise OnboardingError("توکن ربات این اسلات در دسترس نیست")

        def _fail(message: str) -> dict[str, Any]:
            with self.db.session() as session:
                customer = session.get(Customer, int(customer_id))
                if customer is not None:
                    customer.source_channel_status = STATUS_NEEDS_ATTENTION
                    session.commit()
            self._audit("source_channel_failed", customer_id,
                        {"chat_ref": chat_ref, "error": message[:300]}, actor=actor)
            return {"ok": False, "error": message[:300], "chat_ref": chat_ref}

        try:
            payload = self._call(
                token, "getChatMember",
                {"chat_id": chat_ref, "user_id": int(bot_user_id)},
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            return _fail(_error_text(exc))
        if not payload.get("ok"):
            return _fail(str(payload.get("description") or "getChatMember ناموفق بود"))
        status = str((payload.get("result") or {}).get("status") or "")
        if status not in {"administrator", "creator"}:
            return _fail(
                "ربات شما در این کانال ادمین نیست؛ ابتدا ربات را ادمین کنید "
                f"(وضعیت: {status or 'نامشخص'})"
            )
        external_id = chat_ref
        title = ""
        try:
            chat = self._call(token, "getChat", {"chat_id": chat_ref})
            result = chat.get("result") or {}
            external_id = str(result.get("id") or chat_ref)
            title = _clean(result.get("title"), 512)
        except Exception:  # noqa: BLE001 - the membership proof already succeeded
            log.debug("getChat failed for %s; storing the raw reference", chat_ref, exc_info=True)
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            customer.source_channel_ref = external_id[:256]
            customer.source_channel_status = STATUS_VERIFIED
            customer.source_channel_verified_at = self.clock()
            source = (
                session.query(Source)
                .filter(Source.platform == "telegram", Source.external_id == external_id)
                .first()
            )
            if source is None:
                session.add(
                    Source(
                        platform="telegram",
                        external_id=external_id[:256],
                        title=title or chat_ref,
                        kind="channel",
                        permission_status="verified",
                        enabled=True,
                        collector_account_id=int(account_id),
                    )
                )
            else:
                source.title = source.title or title or chat_ref
                source.enabled = True
                source.permission_status = "verified"
            session.commit()
        self._audit(
            "source_channel_verified", customer_id,
            {"chat_ref": chat_ref, "external_id": external_id, "slot": slot},
            actor=actor,
        )
        return {
            "ok": True,
            "chat_ref": chat_ref,
            "external_id": external_id,
            "title": title,
            "status": status,
        }

    # -------------------------------------------------------------- destination

    def check_destination(self, customer_id: int, slot: int, chat_ref: str,
                          *, actor: str = "manager") -> dict[str, Any]:
        """A valid token is not a destination permission.

        ``getChat`` with the bot's own token proves the bot can see the target
        chat; ``getChatMember`` with the verifier bot proves the bot itself is
        a member there. Both answers are needed before the bot may deliver,
        and every failure (network, 429, not an admin) is reported - never
        treated as permission.
        """
        if int(slot) not in SLOTS:
            raise OnboardingError("شمارهٔ اسلات باید ۱ یا ۲ باشد")
        slot = int(slot)
        chat_ref = _chat_ref(chat_ref, "مقصد")
        with self.db.session() as session:
            row = self._ensure_row(session, int(customer_id))
            account_id = getattr(row, f"slot{slot}_account_id")
            bot_user_id = getattr(row, f"slot{slot}_bot_user_id")
        if not account_id or not bot_user_id:
            raise OnboardingError("ابتدا ربات این اسلات را با getMe تأیید کنید")
        token = self.bots.credentials.get_bot_token(int(account_id))
        if not token:
            raise OnboardingError("توکن این ربات در دسترس نیست")
        verifier_token = self.bots.credentials.get_bot_token(
            int(self.policy()["verifier_account_id"])
        )

        result: dict[str, Any] = {
            "slot": slot,
            "bot_user_id": bot_user_id,
            "chat_ref": chat_ref,
            "chat_title": "",
            "status": STATUS_NEEDS_ATTENTION,
            "is_member": False,
            "can_send": False,
            "error": "",
        }
        try:
            chat = self._call(token, "getChat", {"chat_id": chat_ref})
            if not chat.get("ok"):
                result["error"] = str(
                    chat.get("description") or "دسترسی ربات به مقصد تأیید نشد"
                )[:300]
            else:
                info = chat.get("result") or {}
                result["chat_title"] = str(
                    info.get("title") or info.get("username") or ""
                )[:120]
                if not verifier_token:
                    result["error"] = (
                        "توکن ربات بررسی‌کننده پیدا نشد؛ عضویت ربات در مقصد "
                        "قابل بررسی نیست"
                    )
                else:
                    member = self._call(
                        verifier_token,
                        "getChatMember",
                        {"chat_id": chat_ref, "user_id": int(bot_user_id)},
                    )
                    if not member.get("ok"):
                        result["error"] = str(
                            member.get("description")
                            or "getChatMember برای ربات در مقصد ناموفق بود"
                        )[:300]
                    else:
                        accepted, can_send, status = _member_verdict(
                            member.get("result") or {}
                        )
                        result["is_member"] = accepted
                        result["can_send"] = can_send
                        result["status"] = (
                            STATUS_VERIFIED if accepted else STATUS_NEEDS_ATTENTION
                        )
                        if not accepted:
                            result["error"] = (
                                f"ربات در مقصد عضو نیست (وضعیت: {status or 'نامشخص'})"
                            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            result["error"] = _error_text(exc)[:300]

        self._audit(
            "onboarding_bot_destination_checked",
            int(customer_id),
            {
                "slot": slot,
                "chat_ref": chat_ref,
                "status": result["status"],
                "error": result["error"],
            },
            actor=actor,
        )
        return result

    # ------------------------------------------------------------------ verdict

    def refresh(self, customer_id: int, *, actor: str = "system") -> dict[str, Any]:
        """Recompute the overall verdict and mirror it on the customer row."""
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise OnboardingError("مشتری پیدا نشد")
            row = self._ensure_row(session, int(customer_id))
            state = self._overall(row, customer)
            previous = str(customer.onboarding_state or "")
            customer.onboarding_required = state != STATUS_VERIFIED
            customer.onboarding_state = state
            if state == STATUS_VERIFIED and row.activated_at is None:
                row.activated_at = self.clock()
            session.commit()
            activated_now = state == STATUS_VERIFIED and previous != STATUS_VERIFIED
        if activated_now:
            self._audit("subscription_activated", customer_id, {"state": state}, actor=actor)
        elif previous != state:
            self._audit(
                "onboarding_state_changed",
                customer_id,
                {"previous": previous, "now": state},
                actor=actor,
            )
        return self.row(customer_id)

    def _mark_slot(self, customer_id: int, slot: int, status: str, message: str) -> None:
        """Persist a slot verdict and immediately re-mirror the gate verdict."""
        with self.db.session() as session:
            row = self._ensure_row(session, customer_id)
            setattr(row, f"slot{slot}_status", status)
            setattr(row, f"slot{slot}_last_error", (message or "")[:300])
            if status != STATUS_VERIFIED:
                setattr(row, f"slot{slot}_verified_at", None)
            session.commit()
        self.refresh(customer_id)

    # ----------------------------------------------------------------- periodic

    def verify_all(self, *, actor: str = "system") -> dict[str, Any]:
        """Re-check every onboarded subscriber: bots with getMe, channel with
        getChatMember. A member who left loses the verified verdict."""
        checked = changed = 0
        failures: list[dict[str, Any]] = []
        with self.db.session() as session:
            ids = [
                int(row[0])
                for row in session.query(SubscriberOnboarding.customer_id).all()
            ]
        policy_enabled = self.policy()["enabled"]
        for customer_id in ids:
            checked += 1
            with self.db.session() as session:
                row = self._ensure_row(session, customer_id)
                previous = self._overall(row, session.get(Customer, customer_id))
                slots = [
                    number
                    for number in SLOTS
                    if getattr(row, f"slot{number}_account_id")
                    and getattr(row, f"slot{number}_status") == STATUS_VERIFIED
                ]
            for slot in slots:
                try:
                    self.reverify_bot(customer_id, slot, actor=actor)
                except OnboardingError as exc:
                    failures.append({"customer_id": customer_id, "slot": slot,
                                     "error": str(exc)})
            if policy_enabled:
                try:
                    self.check_channel(customer_id, actor=actor)
                except OnboardingError as exc:
                    failures.append({"customer_id": customer_id, "channel": str(exc)})
            current = self.refresh(customer_id, actor=actor)["state"]
            if current != previous:
                changed += 1
        self._setting_set(LAST_SCAN_KEY, self.clock().isoformat())
        self._audit("onboarding_scan", "all",
                    {"checked": checked, "changed": changed, "failures": len(failures)},
                    actor=actor)
        return {"checked": checked, "changed": changed, "failures": failures}

    def verify_due(self, interval_seconds: int = DEFAULT_SCAN_INTERVAL_SECONDS) -> dict[str, Any]:
        """Periodic re-verification hook for the app's maintenance loop."""
        if not self.policy()["enabled"]:
            return {"checked": 0, "skipped": True}
        last = self._setting_get(LAST_SCAN_KEY, "")
        if last:
            try:
                previous = datetime.fromisoformat(str(last))
            except ValueError:
                previous = None
            if previous is not None and self.clock() - previous < timedelta(
                seconds=int(interval_seconds)
            ):
                return {"checked": 0, "skipped": True}
        return self.verify_all(actor="system")


def _blocked_reason(customer: Customer | None) -> str:
    """The engine's own verdict for this customer (never a second copy)."""
    if customer is None:
        return ""
    from .gate import blocked_reason

    return blocked_reason(customer) or ""


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""
