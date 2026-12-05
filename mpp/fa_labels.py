"""One Persian label table shared by every interface.

The web console, the Studio window, the desktop app, the owner bot and the
customer bot all describe the same database statuses. Keeping one table here
means a status can never be translated two different ways, and the console gets
the ready labels from ``labels_payload()`` instead of shipping its own copy in
JavaScript.

Only labels live here: no formatting, no business rules. A value that is not in
a table is returned unchanged (or as ``default``) so an unknown status shows up
as itself instead of being silently hidden.
"""

from __future__ import annotations

# Operational statuses: customers, bots, sessions, tunnels, helpers, deliveries,
# repetition chains, links and onboarding state share this vocabulary.
STATUS_FA: dict[str, str] = {
    "active": "فعال",
    "inactive": "غیرفعال",
    "enabled": "فعال",
    "disabled": "غیرفعال",
    "suspended": "تعلیق‌شده",
    "paused": "مکث",
    "stopped": "متوقف‌شده",
    "running": "در حال اجرا",
    "starting": "در حال راه‌اندازی",
    "completed": "پایان‌یافته",
    "finished": "پایان‌یافته",
    "authorized": "مجاز",
    "unauthorized": "غیرمجاز",
    "unknown": "نامشخص",
    "unverified": "تأییدنشده",
    "verified": "تأییدشده",
    "valid": "معتبر",
    "invalid": "نامعتبر",
    "ok": "سالم",
    "error": "خطا",
    "failed": "ناموفق",
    "pending": "در انتظار",
    "queued": "در صف",
    "waiting": "در انتظار",
    "parked": "منتظر",
    "publishing": "در حال ارسال",
    "published": "ارسال موفق",
    "expired_in_review": "منقضی‌شده در صف بررسی",
    "sent": "ارسال شد",
    "delivered": "تحویل شد",
    "ignored": "نادیده گرفته شد",
    "needs_review": "نیازمند بررسی",
    "needs_manager_review": "منتظر بررسی مدیر",
    "needs_attention": "نیازمند اصلاح",
    "needs_approval": "نیازمند تأیید",
    "unknown_result": "نتیجهٔ نامشخص",
    "connected": "متصل",
    "disconnected": "قطع",
    "testing": "در حال تست",
    "online": "آنلاین",
    "offline": "آفلاین",
    "expired": "منقضی",
    "cancelled": "لغو شده",
    "trial": "آزمایشی",
    "pending_payment": "در انتظار پرداخت",
    "incomplete": "تکمیل نشده",
    "verifying": "در حال بررسی",
    "checking": "در حال بررسی",
    "member": "عضو",
    "joined": "عضو شده",
    "not_joined": "عضو نشده",
    "left": "خارج‌شده",
    "needs_login": "نیازمند ورود",
    "needs_relogin": "نیازمند ورود مجدد",
    "flood": "محدودیت ارسال",
    "flood_wait": "انتظار محدودیت",
    "bot_not_member": "ربات عضو نیست",
    "permission": "بدون مجوز",
    "blocked": "مسدود",
    "assigned": "تخصیص‌یافته",
    "in_progress": "در حال انجام",
    "helper_joined": "عضو شده",
    "bot_add_attempted": "تلاش افزودن ربات",
    "bot_added": "ربات افزوده شد",
    "review": "در بازبینی",
    "no_route": "بدون مسیر",
}

# Money receipts have their own wording ("در انتظار بررسی", not "در انتظار").
PAYMENT_STATUS_FA: dict[str, str] = {
    "pending": "در انتظار بررسی",
    "approved": "تایید شده",
    "rejected": "رد شده",
}

# Destination account health: a judgement about whether a group can still be
# posted to, which is not the same vocabulary as a task status.
ACCOUNT_HEALTH_FA: dict[str, str] = {
    "healthy": "سالم",
    "degraded": "کاهش موقت",
    "blocked": "توقف سرویس",
    "error_permanent": "خطای دائمی",
    "paused": "مکث حساب",
    "disabled": "غیرفعال",
    "idle": "بدون فعالیت",
    "never": "بدون سابقه",
}

PLATFORM_FA: dict[str, str] = {
    "telegram": "تلگرام",
    "instagram": "اینستاگرام",
    "rubika": "روبیکا",
    "bale": "بله",
    "mock": "آزمایشی",
}

DESTINATION_KIND_FA: dict[str, str] = {
    "channel": "کانال",
    "group": "گروه",
    "supergroup": "گروه",
    "chat": "گفتگو",
    "private": "چت خصوصی",
}


def _label(mapping: dict[str, str], value: object, default: str = "—") -> str:
    raw = str(value or "").strip()
    if not raw:
        return default
    return mapping.get(raw.lower(), raw)


def status_fa(value: object, default: str = "—") -> str:
    """Persian label for an operational status; unknown values pass through."""
    return _label(STATUS_FA, value, default)


def platform_fa(value: object, default: str = "—") -> str:
    return _label(PLATFORM_FA, value, default)


def kind_fa(value: object, default: str = "—") -> str:
    return _label(DESTINATION_KIND_FA, value, default)


def labels_payload() -> dict[str, dict[str, str]]:
    """The tables the web console renders with, sent by the server.

    The browser keeps no label table of its own, so a wording change here reaches
    the console without touching JavaScript.
    """
    return {
        "status": dict(STATUS_FA),
        "platform": dict(PLATFORM_FA),
        "kind": dict(DESTINATION_KIND_FA),
    }
