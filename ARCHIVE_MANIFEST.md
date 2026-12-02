# ARCHIVE_MANIFEST — فایل‌های منسوخ و کاندیدای حذف

**به‌روزرسانی 2026-11-28 (بازگردانی با درخواست مالک):** قابلیت «شماره مجازی
(اکانت شخصی Telethon)» و «تونل محلی» دوباره فعال شد. فایل‌های
`mpp/platforms/telegram_session.py`، `mpp/platforms/telegram_joiner.py`،
`tests/test_join_links.py`، دستورهای `mpp auth` / `mpp join-links` /
`mpp export-invites` و وابستگی‌های `telethon` و `PySocks` بازگردانده شدند.
همچنین `mpp/platforms/telegram/user_adapter.py` (ارسال با اکانت شخصی) و بستهٔ
`mpp/tunnel/` (تونل محلی Xray/sing-box/MTProto) اضافه شدند. تنظیمات محرمانهٔ
تونل فقط در `config/proxy/` (در `.gitignore`) نگهداری می‌شود و هرگز چاپ نمی‌شود.

**وضعیت قبلی: حذف انجام شده بود (با تأیید صریح مالک، 2026-11-28).**

حذف‌شده‌ها: `mpp/platforms/telegram_session.py`، `mpp/platforms/telegram_joiner.py`،
`mpp/admin/local.py`، `mpp/admin/local_manager.py`، `tests/test_join_links.py` و
محتوای `saas/`. هیچ ایمپورتی به آن‌ها نمانده است (با grep تأیید شد) و تست‌های
نگهبان در `tests/test_telegram_session.py` جلوی بازگشتشان را می‌گیرند.

نکته: پوشهٔ `saas/` کامل خالی شده اما خود پوشهٔ خالی توسط یک فرایند باز (احتمالاً
پنجرهٔ باز Explorer یا واچر فایل‌سیستم) قفل است؛ با بستن آن، `rmdir saas` آن را
حذف می‌کند.

آخرین بازبینی: ۱۴۰۵/۰۹/۰۷ (2026-11-28)

---

## ۱. سطح Telethon / MTProto (سیاست: فقط Bot API)

این فایل‌ها در این نسخه **از کار انداخته شده‌اند**: هیچ ماژولی آن‌ها را ایمپورت
نمی‌کند، دستورهای CLI مربوطه (`auth`, `join-links`, `export-invites`) از
`mpp/cli.py` حذف شده‌اند و فیلدهای `api_id`, `api_hash`, `user_phone`,
`user_session_path` از مدل کانفیگ برداشته شده‌اند (کلیدهای باقی‌مانده در
`settings.toml` نادیده گرفته می‌شوند و کرش نمی‌کنند).

| فایل | چرا کاندیدای حذف است | ریسک حذف |
|---|---|---|
| `mpp/platforms/telegram_session.py` | سشن حساب شخصی (MTProto)؛ خارج از سیاست پروژه | هیچ ایمپورتی ندارد |
| `mpp/platforms/telegram_joiner.py` | عضویت/دعوت با حساب شخصی | هیچ ایمپورتی ندارد |
| `data/user.session` (اگر ساخته شود) | فایل سشن؛ نباید وجود داشته باشد | — |

وابستگی اختیاری `telethon` هم از `pyproject.toml` حذف شد.

## ۲. ماژول‌های مرده در پنل محلی

| فایل | وضعیت |
|---|---|
| `mpp/admin/local.py` | هیچ ایمپورتی ندارد (تأیید شد) |
| `mpp/admin/local_manager.py` | هیچ ایمپورتی ندارد (تأیید شد) |

## ۳. زیرپروژهٔ ناسازگار

| مسیر | چرا |
|---|---|
| `saas/` | FastAPI + PostgreSQL + Docker + Telethon؛ با «ویندوز محلی، فقط Bot API، بدون سرور» در تضاد است. محتویات آن حذف شد؛ فقط پوشهٔ خالی قفل‌شده باقی مانده است. |

## ۴. آرتیفکت‌های قدیمی

| مسیر | چرا |
|---|---|
| `MultiPlatformPublisher-v3.0.0-final.zip` | نسخهٔ قدیمی درون خود پروژه؛ منبع سردرگمی برای مدل‌های هوش مصنوعی و انسان |
| `data/export-list.txt`, `data/all-groups.txt`, `data/destination-links.txt` | خروجی‌های موقت اسکن (و نه بکاپ) |
| `scripts/groups_page.py` | فقط یک تولیدکنندهٔ HTML جانبی؛ در مسیر اجرا نیست |

## ۵. آنچه حذف نمی‌شود

`data/mpp.db` و `data/backups/` هرگز بخشی از پاک‌سازی نیستند. پاک‌سازی داده‌ها
تنها با دستور صریح `mpp prune --apply` و با قواعد محافظه‌کارانه انجام می‌شود
(`audit_logs` هرگز، مرسوله‌های `pending`/`needs_manager_review` هرگز).

## ۶. بکاپ‌های پیش از مهاجرت v4→v7

در تاریخ 2026-11-28 پیش از اعمال مهاجرت‌ها این دو نسخه ساخته شد:

- `data/backups/pre-migration-20261128-143321.db` (کپی فیزیکی با SQLite backup API)
- `data/backups/mpp-20261128-110314-pre-migration.enc` و `…-110320-…` (بکاپ رمزنگاری‌شدهٔ پروژه؛ دو نسخه چون اولین تلاش پیش از مهاجرت دوبار اجرا شد)
- `_pre_fix_snapshot_20261128_142222/` (اسنپ‌شات کامل `mpp/`, `tests/`, `config/` و فایل دیتابیس)

هیچ‌کدام را بدون تأیید مالک حذف نکنید.
