# CURRENT_STATE — وضعیت فعلی توسعه

**تاریخ ثبت:** ۲۰۲۶-۱۲-۰۵ · **Branch:** `main` · **نسخهٔ پروژه:** `3.0.0`
**Repository:** `alinaziri1381/MultiPlatformPublisher`

> توجه: GitHub هنگام Push اعلام می‌کند مخزن به
> `mralinaziri/MultiPlatformPublisher` منتقل شده است. URL فعلی `origin` با
> redirect کار می‌کند؛ تغییر آن به تصمیم مالک است.

> این سند **حافظهٔ اصلی ایجنت** است. اگر با کد ناسازگار بود، کد مرجع است و این سند
> باید اصلاح شود (AGENTS.md بند ۱ گام ۶).

---

## ۱. تصویر کلی مخزن

| سنجه | مقدار |
|---|---|
| فایل‌های tracked | ۳۱۲ |
| Commitهای تاریخچه | ۲۷ |
| زبان اصلی | Python (پروژه: `mpp/`, تست: `tests/`) |
| CI | `.github/workflows/ci.yml` (Windows: compileall + ruff + pytest) |
| اسکن Secret در CI | `.github/workflows/secret-scan.yml` (درخت کاری + کل تاریخچه) |
| مستندات ریشه | `README.md`, `ARCHITECTURE.md`, `AGENTS.md`, `SECURITY.md` |

## ۲. وضعیت قابلیت‌ها (بر اساس کد واقعی)

| قابلیت | وضعیت | شاهد |
|---|---|---|
| جمع‌آوری `channel_post` با ربات ادمین | `TESTED` | `mpp/collectors/`, `tests/` |
| فیلتر 📞 و فوروارد اصل | `TESTED` | آداپتور تلگرام |
| صف SQLite WAL + TTL + claim | `TESTED` | `mpp/core/queue_manager.py` |
| زمان‌بند هر-حساب-سریالی + pacing | `TESTED` | `mpp/core/scheduler.py` |
| ماشین وضعیت تحویل و `unknown_result` | `TESTED` | `mpp/core/delivery_manager.py` |
| مشتریان، اشتراک، اعتبار، پرداخت دستی | `TESTED` | `mpp/customers/` |
| آداپتور Telegram Bot / Mock | `TESTED` | `mpp/platforms/` |
| Instagram (مسدود عمدی) / Bale / Rubika | `IMPLEMENTED` | ماتریس آداپتورها |
| اکانت شخصی MTProto (Telethon) | `IMPLEMENTED` | `mpp/platforms/telegram_session.py` |
| تونل محلی Bot API | `IMPLEMENTED` | `mpp/tunnel/` |
| رمزنگاری AES-GCM + DPAPI + Redaction | `IMPLEMENTED` | `mpp/security/`, `tests/test_redaction.py` |
| بکاپ رمزنگاری‌شده + بازگردانی | `IMPLEMENTED` | `mpp/backup/` |
| رابط‌ها: ربات مدیر، کنسول وب، دسکتاپ، CLI | `IMPLEMENTED` | `mpp/admin/`, `mpp/dashboard.py`, `mpp/cli.py` |
| **مرکز برند (هاب)** | `IN_PROGRESS` | `mpp/hub/` — **commit نشده** |
| **لایهٔ Cloud / Always-On** | `PLANNED` | هیچ کدی نیست (ADR-004) |
| **Heartbeat و Engine Supervisor** | `PLANNED` | هیچ کدی نیست |

جزئیات نیازمندی‌ها: [`APPROVED_REQUIREMENTS.md`](APPROVED_REQUIREMENTS.md)

## ۳. وضعیت درخت کاری در لحظهٔ ثبت

```text
Branch: main
Modified (12):  ARCHITECTURE.md, mpp/admin/bot.py,
                mpp/admin/control_panel.py, mpp/app.py,
                mpp/customers/payments.py, mpp/database/migrations.py,
                mpp/tunnel/importer.py, tests/conftest.py,
                tests/test_admin_bot.py, tests/test_control_panel.py,
                tests/test_identity_login_ux.py, tests/test_payment_flow.py
New (uncommitted): mpp/hub/ (5 فایل), docs/HUB_BRAND_BOT_FA.md,
                scripts/verify_hub_migration.py, tests/test_hub.py,
                tests/test_hub_brand.py, tests/test_tunnel_stream_settings.py,
                tests/test_tunnel_xhttp.py, reports/ (دادهٔ واقعی، ignored)
```

**تفسیر:** کار روی «مرکز برند» نیمه‌تمام و commit‌نشده است. این کد **حفظ شده** و منتشر
نشده است؛ انتشار آن وظیفهٔ T-001/T-002 است. `reports/` عمداً در `.gitignore` قرار گرفت
چون نام گروه‌های واقعی و `chat_id` دارد.

> ⚠️ Agent بعدی: پیش از ادامهٔ کار روی هاب، `git diff` و `mpp/hub/` را بخوان. این کد
> ممکن است نیمه‌کاره باشد.

## ۴. وضعیت لایهٔ امنیت انتشار (تازه اضافه‌شده در این تاریخ)

| کنترل | وضعیت | فایل |
|---|---|---|
| `.gitignore` سخت‌گیرانه | ✅ | `.gitignore` |
| `.gitattributes` (LF/CRLF/باینری) | ✅ | `.gitattributes` |
| فایل نمونهٔ بدون مقدار | ✅ | `.env.example` |
| اسکنر Secret (سه حالت) | ✅ آزمایش‌شده با کنترل مثبت | `scripts/security/scan_secrets.py` |
| Pre-commit hook | ✅ نصب‌شده در مخزن (نیازمند `core.hooksPath`) | `.githooks/pre-commit` |
| CI اسکن Secret | ✅ | `.github/workflows/secret-scan.yml` |
| پیکربندی Gitleaks | ✅ (Gitleaks روی ماشین مالک نصب نیست) | `.gitleaks.toml` |
| سیاست و رویهٔ Secret | ✅ | `SECURITY.md`, `docs/security/SECRET_MANAGEMENT.md` |

## ۵. نتیجهٔ بررسی‌های واقعی (این تاریخ)

| بررسی | نتیجه |
|---|---|
| اسکن Secret درخت کاری | پاک (پس از allowlist دقیق برای مقادیر جعلی تست) |
| اسکن Secret کل تاریخچه | ۲۷ commit / ۴۹۸ blob — هیچ `.env`، Session، کلید، DB یا بکاپ commit نشده بود |
| کنترل مثبت اسکنر | توکن جعلی کاشته‌شده → شناسایی و `exit 1` |
| تست کامل پروژه | ✅ `847 tests collected` · اجرای کامل `pytest tests -q` روی ویندوز با `exit 0` (۲۰۲۶-۱۲-۰۵) |
| Ruff | ۲ خطای **از پیش موجود** در `tests/test_tunnel_stream_settings.py` (سینتکس فقط Python 3.12) — فایل commit‌نشدهٔ مالک |

## ۶. آنچه **نباید** ادعا شود

- ❌ «لایهٔ Cloud پیاده شده است» — هیچ کد Cloudflare/Worker/Heartbeat در مخزن نیست.
- ❌ «هاب نهایی شده است» — کد commit نشده و تست پذیرش آن باز است.
- ❌ «همهٔ تست‌ها در CI سبز است» — آخرین اجرای محلی ملاک است، نه ادعا.
- ❌ «Gitleaks در CI اجرا می‌شود» — اسکنر داخلی اجرا می‌شود؛ Gitleaks فقط اگر نصب شود.

## ۷. قدم بعدی پیشنهادی

1. T-001: بازبینی، اسکن و commit ماژول هاب در یک Commit جدا (`feat(hub): ...`).
2. T-002: commit ۱۲ فایل تغییرکرده در گروه‌های منطقی.
3. T-003: فعال‌سازی GitHub Secret Scanning از پنل.
4. T-010: تصمیم مالک دربارهٔ سرویس Cloud پیش از هر کد Always-On.
