# معیارهای پذیرش فاز ۱

**پیش‌نیاز:** تأیید گزارش فاز صفر و تصمیم‌های دامنه §۴ از سوی مدیر.

**دامنه فاز ۱:** زیرساخت دیتابیس، رسانه، دریافت، صف، Mock Adapter، اسکلت آداپتور تلگرام، ماشین وضعیت تحویل، امنیت پایه، لاگ. **هیچ ارسال واقعی انبوهی در فاز ۱ انجام نمی‌شود.**

---

## ۱. دامنه دقیق فاز ۱

| ماژول | شامل | خارج از دامنه |
|---|---|---|
| `database/` | Models، Migrations، Connection با WAL | PostgreSQL |
| `media/` | ذخیره دائمی، SHA-256 Dedup، پاک‌سازی Temp | OCR، تحلیل تصویر |
| `core/content_engine/` | دریافت، نرمال‌سازی، ثبت `messages`، تشخیص تکراری | بازنویسی متن |
| `core/routing_engine/` | تطبیق منبع با مقصدهای مجاز | عضویت خودکار |
| `core/queue_manager/` | صف پایدار، اولویت، TTL | زمان‌بند کامل (فاز ۳) |
| `core/delivery_manager/` | ماشین وضعیت، `unknown_result` | تلاش مجدد خودکار |
| `core/formatter/` | اعتبارسنجی طول/ابعاد/حجم | تغییر معنا |
| `platforms/mock_adapter/` | شبیه‌ساز کامل خطاها | — |
| `platforms/telegram/` | اسکلت Bot API + MTProto با Toggle | تست زنده (فاز ۲) |
| `security/` | DPAPI + AES-256-GCM | Credential Manager |
| `logs/` | Rotating + Redaction | — |
| `tests/` | Unit + Integration با Mock | Load test (فاز ۷) |

### ۱.۱ تعداد جداول فاز ۱

با حذف زیرسیستم‌های §۴، ۱۶ جدول لازم است (نه ۲۰):

```
messages, media_assets, sources, destinations, accounts, bots,
platform_connections, publication_runs, publication_jobs, deliveries,
delivery_attempts, settings, audit_logs, backups, formatter_rules,
source_checkpoints, account_rate_limits
```

`links`, `link_memberships`, `contacts`, `contact_sources` از فاز ۱ خارج هستند.

---

## ۲. معیارهای پذیرش

### AC-01 — اسکلت پروژه

- ساختار پوشه‌ها مطابق سند، بدون ماژول خارج از دامنه.
- `pyproject.toml` با Python 3.11+ و وابستگی‌های قفل‌شده.
- `pytest` بدون خطا اجرا شود.

**روش بررسی:** `pytest -q` → خروجی سبز.

### AC-02 — دیتابیس

- Migrations همه ۱۶ جدول را بسازد.
- `PRAGMA journal_mode` در **هر** اتصال `wal` باشد.
- `foreign_keys=ON` و `busy_timeout=10000` در هر اتصال.
- Unique constraintهای زیر وجود داشته باشند و تست شوند:
  - `(source_id, source_message_id)` در `messages`
  - `sha256_hash` در `media_assets`
  - `(job_id, destination_id, operation_type)` در `deliveries`

**روش بررسی:** تست یکپارچه که یک connection جدید باز می‌کند و PRAGMAها را می‌خواند + تست نقض Unique.

### AC-03 — Dedup رسانه

- یک فایل دو بار ذخیره شود → یک `media_asset` و دو رکورد `messages` که به همان asset اشاره می‌کنند.
- فایل متفاوت با هش متفاوت → دو asset.

**روش بررسی:** تست با دو فایل موقت.

### AC-04 — Temp Cleanup

- فایل‌های `media/temp/` پس از پایان قطعی Job حذف شوند.
- فایل‌های اصلی (`media/storage/`) هرگز حذف نشوند.

**روش بررسی:** تست چرخه عمر Job + بررسی وجود فایل.

### AC-05 — ماشین وضعیت تحویل

- همه گذارهای مجاز پوشش داده شوند:
  `pending → publishing → published|failed|needs_manager_review|stopped|unknown_result`
- گذار غیرمجاز رد شود.
- `unknown_result` هرگز به‌صورت خودکار به `pending` برنگردد.

**روش بررسی:** تست پارامتری روی همه جفت وضعیت‌ها.

### AC-06 — قاعده تراکنش

- هیچ تراکنش دیتابیس در حین درخواست شبکه باز نماند.
- الگو: `publishing` + `COMMIT` → عملیات شبکه → تراکنش کوتاه جدید.

**روش بررسی:** تست با Adapter کند؛ Assert اینکه connection در حین فراخوانی شبکه تراکنش باز ندارد (مثلاً با Instrument کردن `BEGIN`/`COMMIT`).

### AC-07 — Mock Adapter

- شبیه‌سازی `FloodWait`, `denied`, `unknown`, قطعی اینترنت, Timeout, `429`, موفقیت.
- یک سناریوی End-to-End: دریافت → نرمال‌سازی → Job → Deliveries → Mock Publish → `published`.

**روش بررسی:** تست یکپارچه با ۱۰۰۰ پیام بدون شبکه.

### AC-08 — پنجره زمانی (اسکلت)

- ساعت `10:00–22:00`: پذیرش کار جدید مجاز.
- بیرون پنجره: کار جدید رد و Job به `pending` می‌ماند.
- `22:00`: `Graceful Drain` شروع شود و کارهای در حال ارسال حداکثر ۶۰ ثانیه فرصت داشته باشند.

**روش بررسی:** تست با Clock قابل‌تزریق (بدون وابستگی به ساعت واقعی).

### AC-09 — امنیت

- کلید اصلی با DPAPI محافظت شود.
- توکن/Session با AES-256-GCM رمز شوند.
- فایل رمزنگاری‌شده روی دیسک قابل خواندن نباشد.

**روش بررسی:** تست round-trip + بررسی اینکه بایت‌های فایل شامل متن اصلی نیستند.

### AC-10 — تک‌نسخه‌ای

- پروسه دوم با پیام واضح و کد خروجی غیرصفر متوقف شود.

**روش بررسی:** تست با `subprocess` روی ویندوز (در CI با Mock).

### AC-11 — لاگ و Redaction

- توکن، Session، شماره تلفن و رمز هرگز در لاگ ظاهر نشوند.
- یک Canary Value در تست استفاده شود و Assert عدم وجود.

**روش بررسی:** تست Redaction با چند الگو.

### AC-12 — مسیر محلی

- هیچ کدی خارج از ریشه پروژه فایل ننویسد.
- مسیرها با `pathlib` و سازگار با ویندوز.

**روش بررسی:** تست `Path.resolve().is_relative_to(ROOT)`.

### AC-13 — Telegram Adapter (اسکلت)

- Bot API: کلاس Client با متدهای `send_message`, `send_photo`, `get_chat_member`.
- MTProto: کلاس Client با `iter_messages`, `send_message` (فقط برای منابع متعلق به کاربر).
- `Feature Toggle` برای هر دو.
- **تست زنده در فاز ۱ انجام نمی‌شود**؛ فقط Mock.

**روش بررسی:** تست واحد با HTTP/Mock سمت کلاینت.

### AC-14 — پوشش تست

- پوشش خطوط ≥ ۸۰٪ برای `core/`, `platforms/`, `database/`, `security/`.
- `pytest --cov` اجرا و گزارش ذخیره شود.

**روش بررسی:** خروجی `coverage`.

### AC-15 — ممیزی ویندوز

- `scripts/phase0_env_audit.py` روی ماشین هدف با `hard_failures=[]` اجرا شود.
- خروجی JSON پیوست گزارش شود.

**روش بررسی:** اجرای دستی و بررسی `summary.hard_failures`.

---

## ۳. Definition of Done فاز ۱

- [ ] همه AC-01 تا AC-15 سبز
- [ ] `pytest -q` بدون خطا
- [ ] `coverage ≥ 80%`
- [ ] ممیزی ویندوز بدون خطای سخت
- [ ] مستندات `docs/` به‌روزرسانی‌شده
- [ ] هیچ کد انتشار انبوه واقعی فعال نباشد
- [ ] گزارش فاز ۱ تحویل مدیر

---

## ۴. خارج از دامنه فاز ۱

- انتشار واقعی به مقصدهای تلگرام (فاز ۲، پس از تحویل حساب‌ها)
- زمان‌بند چندحسابی (فاز ۳)
- آداپتور اینستاگرام (فاز ۴؛ مسدود)
- بله و روبیکا (فاز ۵؛ غیرفعال)
- لینک و عضویت (حذف‌شده از دامنه)
- بانک شماره تلفن (حذف‌شده از دامنه)
- Backup/Restore کامل (فاز ۶)
- Load Test (فاز ۷)
