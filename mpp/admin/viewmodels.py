"""UI-ready view models for the local desktop panel.

Everything here is plain data (dicts/lists/strings) so the layout layer stays
dumb and every screen can be tested headlessly without a display. No value is
invented: each number comes from the database or the running App.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..database.clock import utcnow

FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

TONE_SUCCESS = "ok"
TONE_WARNING = "warn"
TONE_DANGER = "bad"
TONE_MUTED = "muted"
TONE_NORMAL = "fg"


def fa_digits(value: Any) -> str:
    return str(value).translate(FA_DIGITS)


def fa_int(value: Any) -> str:
    try:
        return fa_digits(f"{int(value):,}".replace(",", "٬"))
    except (TypeError, ValueError):
        return "—"


def fa_dt(value: datetime | None) -> str:
    if not value:
        return "—"
    return fa_digits(value.strftime("%Y-%m-%d %H:%M"))


def fa_ago(value: datetime | None) -> str:
    if not value:
        return "—"
    delta = utcnow() - value
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return "آینده"
    if seconds < 60:
        return f"{fa_digits(seconds)} ثانیه پیش"
    if seconds < 3600:
        return f"{fa_digits(seconds // 60)} دقیقه پیش"
    if seconds < 86400:
        return f"{fa_digits(seconds // 3600)} ساعت پیش"
    return f"{fa_digits(seconds // 86400)} روز پیش"


HEALTH_LABELS = {
    "healthy": "سالم",
    "attention": "نیازمند توجه",
    "critical": "بحرانی",
    "stopped": "متوقف",
}


def system_health(status: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
    """The single health verdict used by the dashboard banner and the header pills."""
    permanent = int(summary.get("permanent_errors", 0))
    temporary = int(summary.get("temporary_errors", 0))
    unknown = int(summary.get("unknown", 0))
    review = int(summary.get("review", 0))
    blocked = int(summary.get("blocked_destinations", 0))
    reasons: list[str] = []
    key, tone = "healthy", TONE_SUCCESS
    if status.get("global_stop"):
        key, tone = "stopped", TONE_DANGER
        reasons.append("کلید توقف سراسری فعال است")
    if permanent:
        key, tone = "critical", TONE_DANGER
        reasons.append(f"{fa_int(permanent)} خطای دائمی در مقصدها")
    if unknown:
        key, tone = "critical", TONE_DANGER
        reasons.append(f"{fa_int(unknown)} ارسال با نتیجهٔ نامشخص")
    if key == "healthy" and (
        temporary or review or blocked or status.get("forwarding_paused")
    ):
        key, tone = "attention", TONE_WARNING
        if blocked:
            reasons.append(
                f"{fa_int(blocked)} گروه به‌دلیل پایان اعتبار/سهمیهٔ مشتری متوقف است"
            )
        if temporary:
            reasons.append(f"{fa_int(temporary)} خطای موقت در انتظار تلاش مجدد")
        if review:
            reasons.append(f"{fa_int(review)} تحویل منتظر بررسی مدیر")
        if status.get("forwarding_paused"):
            reasons.append("انتشار به‌دست مدیر مکث شده است")
    if key == "healthy" and not summary.get("published"):
        reasons.append("هنوز ارسال موفقی ثبت نشده است")
    return {"key": key, "tone": tone, "label": HEALTH_LABELS[key], "reasons": reasons}


# --------------------------------------------------------------------- dashboard


def _collection_state(status: dict[str, Any]) -> tuple[str, str, str]:
    """(value, tone, note) for the source-collection card."""
    mock = status.get("mock_mode")
    bot = status.get("bot") or {}
    if mock:
        return "حالت آزمایشی", TONE_MUTED, "Mock روشن است؛ هیچ تماسی با تلگرام انجام نمی‌شود"
    if not bot.get("enabled"):
        return "خاموش", TONE_DANGER, "گیرندهٔ ربات مدیر غیرفعال یا توکن تنظیم نشده است"
    last_poll = bot.get("last_poll")
    if not last_poll:
        return "بدون دریافت", TONE_WARNING, "هنوز اولین دریافت از تلگرام کامل نشده است"
    try:
        age = (utcnow() - datetime.fromisoformat(str(last_poll))).total_seconds()
    except (TypeError, ValueError):
        age = 0
    if age > 120:
        return "کند/قطع", TONE_WARNING, f"آخرین دریافت {fa_ago(datetime.fromisoformat(str(last_poll)))}"
    return "فعال", TONE_SUCCESS, f"آخرین دریافت {fa_ago(datetime.fromisoformat(str(last_poll)))}"


def _network_state(status: dict[str, Any]) -> tuple[str, str, str]:
    mock = status.get("mock_mode")
    bot = status.get("bot") or {}
    if mock:
        return "آفلاین (Mock)", TONE_MUTED, "در حالت آزمایشی نیازی به اینترنت نیست"
    error = str(bot.get("last_error") or "")
    if error:
        return "خطای اتصال", TONE_DANGER, error[:120]
    if bot.get("enabled") and bot.get("last_poll"):
        return "متصل", TONE_SUCCESS, "آخرین تماس با Bot API موفق بود"
    return "نامشخص", TONE_WARNING, "شاهد تازه‌ای از اتصال وجود ندارد"


def _forward_state(status: dict[str, Any]) -> tuple[str, str, str]:
    if status.get("global_stop"):
        return "توقف سراسری", TONE_DANGER, "ارسال تا آزادسازی کلید توقف متوقف است"
    if status.get("forwarding_paused"):
        return "مکث‌داده‌شده", TONE_WARNING, "انتشار به‌دست مدیر متوقف شده است (صف حفظ می‌شود)"
    if not status.get("mock_mode") and not status.get("first_run_armed"):
        return "منتظر تأیید", TONE_WARNING, "اولین اجرای واقعی تأیید نشده است"
    return "فعال", TONE_SUCCESS, f"پنجرهٔ کاری: {status.get('window', '—')}"


def dashboard(app) -> dict[str, Any]:
    status = app.status()
    summary = app.monitoring_summary() if hasattr(app, "monitoring_summary") else {}
    queue = status.get("queue", {})
    lag = status.get("queue_lag", {})
    alerts = status.get("alerts", []) or []

    forward_value, forward_tone, forward_note = _forward_state(status)
    collect_value, collect_tone, collect_note = _collection_state(status)
    net_value, net_tone, net_note = _network_state(status)

    temporary = int(summary.get("temporary_errors", 0))
    permanent = int(summary.get("permanent_errors", 0))
    unknown = int(summary.get("unknown", 0))
    review = int(summary.get("review", 0))
    last_success = summary.get("last_success_at")

    cards = [
        {
            "key": "app",
            "label": "وضعیت برنامه",
            "value": "در حال اجرا",
            "tone": TONE_SUCCESS,
            "note": "حالت Mock" if status.get("mock_mode") else "حالت واقعی (ارسال زنده)",
        },
        {
            "key": "forward",
            "label": "سرویس فوروارد",
            "value": forward_value,
            "tone": forward_tone,
            "note": forward_note,
        },
        {
            "key": "collector",
            "label": "جمع‌آوری از کانال منبع",
            "value": collect_value,
            "tone": collect_tone,
            "note": collect_note,
        },
        {
            "key": "network",
            "label": "اتصال اینترنت",
            "value": net_value,
            "tone": net_tone,
            "note": net_note,
        },
        {
            "key": "queue",
            "label": "در صف ارسال",
            "value": fa_int(queue.get("pending", 0)),
            "tone": TONE_NORMAL,
            "note": f"در حال ارسال: {fa_int(queue.get('publishing', 0))}",
        },
        {
            "key": "pending",
            "label": "پیام‌های در انتظار",
            "value": fa_int(int(queue.get("pending", 0)) + int(queue.get("publishing", 0))),
            "tone": TONE_WARNING if (queue.get("pending") or 0) else TONE_NORMAL,
            "note": (
                f"نرخ: {fa_digits(lag.get('rate_per_min', 0))}/دقیقه · "
                f"تخمین تخلیه: {fa_int(lag.get('eta_seconds')) if lag.get('eta_seconds') else '—'}"
            ),
        },
        {
            "key": "published",
            "label": "تحویل موفق",
            "value": fa_int(summary.get("published", 0)),
            "tone": TONE_SUCCESS,
            "note": f"۲۴ ساعت اخیر: {fa_int(summary.get('published_24h', 0))}",
        },
        {
            "key": "failed",
            "label": "تحویل ناموفق",
            "value": fa_int(summary.get("failed", 0)),
            "tone": TONE_DANGER if summary.get("failed") else TONE_NORMAL,
            "note": f"منتظر بررسی مدیر: {fa_int(review)}",
        },
        {
            "key": "temp_errors",
            "label": "خطاهای موقت",
            "value": fa_int(temporary),
            "tone": TONE_WARNING if temporary else TONE_SUCCESS,
            "note": "خودکار دوباره تلاش می‌شوند",
        },
        {
            "key": "perm_errors",
            "label": "خطاهای دائمی",
            "value": fa_int(permanent),
            "tone": TONE_DANGER if permanent else TONE_SUCCESS,
            "note": "تکرار خودکار ممنوع؛ نیازمند تصمیم مدیر",
        },
        {
            "key": "last_success",
            "label": "آخرین فعالیت موفق",
            "value": fa_dt(last_success) if last_success else "—",
            "tone": TONE_NORMAL,
            "note": fa_ago(last_success) if last_success else "هنوز ارسال موفقی ثبت نشده",
        },
        {
            "key": "unknown",
            "label": "نتیجهٔ نامشخص",
            "value": fa_int(unknown),
            "tone": TONE_DANGER if unknown else TONE_SUCCESS,
            "note": "بدون ارسال مجدد خودکار",
        },
    ]

    return {
        "cards": cards,
        "alerts": [str(a.get("message", "")) for a in alerts],
        "health": system_health(status, summary),
        "status": status,
        "updated_at": utcnow(),
    }


# ------------------------------------------------------------------------ groups


def groups(app, filter_text: str = "", status_key: str | None = None) -> list[dict[str, Any]]:
    rows = app.group_health()
    needle = (filter_text or "").strip().lower()
    out: list[dict[str, Any]] = []
    for row in rows:
        if needle and needle not in " ".join(
            str(row.get(key, "")).lower()
            for key in ("title", "external_id", "customer_code", "account_label")
        ):
            continue
        if status_key and row["status_key"] != status_key:
            continue
        out.append(
            {
                **row,
                "last_success_fa": fa_dt(row.get("last_success_at")),
                "last_error_fa_when": fa_dt(row.get("last_error_at")),
                "pending_fa": fa_int(row.get("pending", 0)),
                "published_fa": fa_int(row.get("published", 0)),
                "failed_fa": fa_int(row.get("failed", 0)),
                "retry_fa": (
                    fa_dt(row.get("retry_at")) if row.get("retry_at") else "—"
                ),
                "permission_fa": {
                    "permitted": "مجاز",
                    "denied": "رد شده",
                    "unknown": "نامشخص",
                }.get(row.get("permission_status", ""), "—"),
            }
        )
    return out


def group_history(app, destination_id: int, limit: int = 50) -> list[dict[str, Any]]:
    return [
        {
            **row,
            "updated_fa": fa_dt(row.get("updated_at")),
        }
        for row in app.group_history(destination_id, limit=limit)
    ]


# --------------------------------------------------------------------- customers


def _customer_fields(row: dict[str, Any]) -> dict[str, Any]:
    """Formatting shared by the customer list and the customer detail panel."""
    quota_limit = row["quota_limit"]
    return {
        "balance_fa": fa_int(row["balance"]),
        "quota_used_fa": fa_int(row["quota_used"]),
        "quota_limit_fa": fa_int(quota_limit) if quota_limit else "بدون سقف",
        "quota_fa": (
            f"{fa_int(row['quota_used'])} از {fa_int(quota_limit)}"
            if quota_limit
            else "بدون سقف"
        ),
        "quota_remaining_fa": (
            fa_int(row["quota_remaining"]) if row["quota_remaining"] is not None else "—"
        ),
        "period_fa": f"{fa_int(row['period_days'])} روز",
        "period_start_fa": fa_dt(row["period_start"]),
        "plan_fa": (
            row.get("plan_code")
            or "بدون پلن"
        ),
        "groups_fa": (
            f"{fa_int(row.get('groups_selected', 0))} از {fa_int(row['group_limit'])}"
            if row.get("group_limit")
            else f"{fa_int(row.get('groups_selected', 0))} (بدون سقف)"
        ),
        "daily_fa": (
            f"{fa_int(row.get('daily_used', 0))} از {fa_int(row['daily_limit'])}"
            if row.get("daily_limit")
            else "بدون سقف"
        ),
        "daily_remaining_fa": (
            fa_int(row["daily_remaining"])
            if row.get("daily_remaining") is not None
            else "—"
        ),
        "published_fa": fa_int(row["published"]),
        "failed_fa": fa_int(row["failed"]),
        "review_fa": fa_int(row["review"]),
        "deliveries_fa": fa_int(row["deliveries"]),
    }


def customers(app) -> list[dict[str, Any]]:
    rows = app.customers.list_customers()
    for row in rows:
        row.update(_customer_fields(row))
        row["tone"] = (
            TONE_DANGER if row["overdrawn"]
            else TONE_MUTED if not row["active"]
            else TONE_NORMAL
        )
    return rows


def customer_detail(app, customer_id: int) -> dict[str, Any] | None:
    row = app.customers.get_customer(customer_id)
    if row is None:
        return None
    return {**row, **_customer_fields(row)}


def credit_transactions(app, customer_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
    rows = app.customers.transactions(customer_id, limit=limit)
    for row in rows:
        row.update(
            {
                "amount_fa": ("+" if row["amount"] > 0 else "") + fa_int(row["amount"]),
                "balance_fa": fa_int(row["balance_after"]),
                "created_fa": fa_dt(row["created_at"]),
                "notify_fa": (
                    "ارسال شد" if row["notified_at"] else (row["notify_error"] or "در انتظار")
                ),
            }
        )
    return rows


def customer_usage(app, customer_id: int, limit: int = 50) -> list[dict[str, Any]]:
    rows = app.customers.usage(customer_id, limit=limit)
    for row in rows:
        row["updated_fa"] = fa_dt(row.get("updated_at"))
        row["error_fa"] = row.get("error_code") or ""
    return rows


# ------------------------------------------------------------------------ errors


def errors(app, class_key: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    rows = app.error_feed(limit=limit, class_key=class_key)
    for row in rows:
        row.update(
            {
                "created_fa": fa_dt(row.get("created_at")),
                "updated_fa": fa_dt(row.get("updated_at")),
                "retry_fa": fa_dt(row.get("retry_at")) if row.get("retry_at") else "—",
                "tone": {
                    "permanent": TONE_DANGER,
                    "ambiguous": TONE_WARNING,
                    "temporary": TONE_WARNING,
                }.get(row.get("error_class", ""), TONE_NORMAL),
            }
        )
    return rows


# -------------------------------------------------------------------- emergency


def emergency(app) -> dict[str, Any]:
    status = app.status()
    return {
        "global_stop": bool(status.get("global_stop")),
        "forwarding_paused": bool(status.get("forwarding_paused")),
        "first_run_armed": bool(status.get("first_run_armed")),
        "mock_mode": bool(status.get("mock_mode")),
        "queue": status.get("queue", {}),
        "alerts": [str(a.get("message", "")) for a in (status.get("alerts") or [])],
    }


# ------------------------------------------------------------------ diagnostics


def diagnostics(app) -> dict[str, Any]:
    diag = app.diagnostics()
    db = diag.get("database", {})
    backup = diag.get("backup", {})
    logs = diag.get("logs", {})
    scheduler = diag.get("scheduler", {})
    mode = diag.get("mode", {})
    tasks = diag.get("task_scheduler", {})
    last_backup = backup.get("last") or {}

    def yes_no(value: bool) -> str:
        return "بله" if value else "خیر"

    rows = [
        {"label": "پایگاه داده", "value": "سالم" if db.get("ok") else "خطا", "tone": TONE_SUCCESS if db.get("ok") else TONE_DANGER},
        {"label": "حالت WAL", "value": str(db.get("journal_mode", "—")), "tone": TONE_NORMAL},
        {"label": "یکپارچگی", "value": str(db.get("integrity", "—")), "tone": TONE_NORMAL},
        {"label": "اندازهٔ دیتابیس", "value": f"{fa_int(round((db.get('size_bytes') or 0) / 1_048_576, 1))} مگابایت", "tone": TONE_NORMAL},
        {"label": "فضای آزاد دیسک", "value": f"{fa_digits(diag.get('disk_free_gb', '—'))} گیگابایت", "tone": TONE_NORMAL},
        {"label": "بکاپ خودکار", "value": yes_no(bool(backup.get("enabled"))), "tone": TONE_MUTED},
        {"label": "تعداد بکاپ ثبت‌شده", "value": fa_int(backup.get("count", 0)), "tone": TONE_NORMAL},
        {"label": "آخرین بکاپ", "value": (f"{fa_dt(last_backup.get('created_at'))} · {last_backup.get('kind', '')}" if last_backup else "ثبت نشده"), "tone": TONE_NORMAL},
        {"label": "پوشهٔ بکاپ", "value": str(backup.get("dir", "—")), "tone": TONE_MUTED},
        {"label": "محل لاگ‌ها", "value": str(logs.get("dir", "—")), "tone": TONE_MUTED},
        {"label": "سطح لاگ", "value": str(logs.get("level", "—")), "tone": TONE_MUTED},
        {"label": "زمان‌بند", "value": f"پنجره {scheduler.get('window', '—')} · دستهٔ {fa_digits(scheduler.get('batch_size', '—'))}", "tone": TONE_NORMAL},
        {"label": "فاصلهٔ بین ارسال‌ها", "value": f"{fa_digits(scheduler.get('batch_gap_seconds', '—'))} ثانیه", "tone": TONE_NORMAL},
        {"label": "حالت ایمن (Mock)", "value": yes_no(bool(mode.get("mock_mode"))), "tone": TONE_SUCCESS if mode.get("mock_mode") else TONE_WARNING},
        {"label": "توقف سراسری", "value": yes_no(bool(mode.get("global_stop"))), "tone": TONE_DANGER if mode.get("global_stop") else TONE_SUCCESS},
        {"label": "مکث انتشار", "value": yes_no(bool(mode.get("forwarding_paused"))), "tone": TONE_WARNING if mode.get("forwarding_paused") else TONE_SUCCESS},
        {"label": "تأیید اولین اجرا", "value": yes_no(bool(mode.get("first_run_armed"))), "tone": TONE_SUCCESS if mode.get("first_run_armed") else TONE_WARNING},
        {"label": "منبع کلید رمزنگاری", "value": str(diag.get("secrets", {}).get("key_source", "—")), "tone": TONE_NORMAL},
        {
            "label": "Task Scheduler",
            "value": (
                "ثبت‌شده: " + "، ".join(tasks.get("registered") or [])
                if tasks.get("registered")
                else (tasks.get("detail") or "ثبت نشده")
            ),
            "tone": TONE_SUCCESS if tasks.get("registered") else TONE_MUTED,
        },
        {"label": "ربات مدیر", "value": yes_no(bool(diag.get("bot", {}).get("enabled"))), "tone": TONE_NORMAL},
        {"label": "آخرین تماس با تلگرام", "value": fa_dt(_parse(diag.get("bot", {}).get("last_poll"))), "tone": TONE_NORMAL},
        {"label": "آخرین خطای ربات", "value": str(diag.get("bot", {}).get("last_error") or "—")[:120], "tone": TONE_WARNING if diag.get("bot", {}).get("last_error") else TONE_NORMAL},
        {"label": "محیط اجرا", "value": str(diag.get("env", "")), "tone": TONE_MUTED},
        {"label": "سیاست رازها", "value": str(diag.get("secrets", {}).get("note", "")), "tone": TONE_MUTED},
    ]
    return {"rows": rows, "raw": diag}


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
