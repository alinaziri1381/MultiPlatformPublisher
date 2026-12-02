# P0 — تفکیک حساب صاحب پروژه و ربات مدیر

> **سند تاریخی:** این گزارش پیش از مهاجرت نهایی به معماری «یک ربات Bot API» نوشته شده است. اکنون هیچ حساب شخصی، Telethon، Session یا `api_id/api_hash` در مسیر اجرا وجود ندارد؛ برای معماری فعلی README و RUNBOOK را ببینید.

**تاریخ:** 2026-11-24
**وضعیت:** پیاده‌سازی و تست آفلاین کامل؛ **هیچ ورود، ارسال، عضویت، تغییر مجوز، Arm یا فعال‌سازی حالت واقعی انجام نشد.**
**حالت فعلی دیتابیس:** `mock_mode=true`، `first_run_armed` تنظیم‌نشده، `global_stop` تنظیم‌نشده.

---

## ۱. بکاپ پیش از تغییر و آزمایش Restore

مسیر بکاپ پیش از تغییر:

```
backups/pre-p0-20261124-101236/
```

بکاپ نهایی وضعیت تحویل (پس از همهٔ تغییرات، مسیر پایدار):

```
backups/final-current/
```

(نسخهٔ زمان‌دار متناظر: `backups/final-20261124-104832/`؛ هر دو با checksum و Restore آزمایش‌شده.)

محتویات:

| فایل | توضیح |
|---|---|
| `project.tar.gz` | کل پروژه شامل source، tests، docs، `.git`، `config/settings.toml`، `data/mpp.db` و کلید DPAPI؛ بدون `.venv` و cache |
| `database.enc` | بکاپ رمزنگاری‌شدهٔ SQLite با همان کلید مستر |
| `mpp.db.raw` | کپی خام دیتابیس پیش از مهاجرت |
| `master.key` | کلید مستر محافظت‌شده با DPAPI (مخصوص همین کاربر ویندوز) |
| `settings.toml` | تنظیمات فعال |
| `SHA256SUMS.txt` | checksum همهٔ فایل‌ها |

آزمایش Restore روی نسخهٔ جداگانه:

- آرشیو در `backups/pre-p0-20261124-101236/restore-test/` استخراج شد.
- `mpp restore database.enc` با کد استخراج‌شده و کلید همان آرشیو اجرا شد.
- نتیجه: `global_stop=true`، `integrity_check=ok`، تعداد ردیف‌ها برابر اصل:
  accounts=1، bots=0، platform_connections=0، sources=1، destinations=1،
  publication_jobs=6، deliveries=6، schema_migrations=3 (پس از مهاجرت).
- checksum همهٔ فایل‌ها با `sha256sum -c` تأیید شد.

---

## ۲. مدل مالکیت و جداسازی

### حساب شخصی صاحب پروژه (MTProto)

- `accounts.kind = "user"`.
- Session با `CredentialStore.set_platform_credential` در جدول `platform_connections` ذخیره می‌شود؛
  AES-256-GCM با AAD = `conn:telegram:<account_id>`.
- ورود فقط با `mpp login` تعاملی: شماره، کد و رمز 2FA توسط خود صاحب حساب با
  `input`/`getpass` وارد می‌شود؛ هیچ‌کدام در argv، لاگ یا خروجی چاپ نمی‌شوند.
- Collector برای هر Source، session همان حساب مالک را از store رمزگشایی می‌کند.
- `MPP_TELETHON_SESSION` دیگر توسط Collector یا `build_adapters` استفاده نمی‌شود.

### ربات متعلق به مدیر (Bot API)

- `accounts.kind = "bot"`.
- توکن در جدول `bots` با AAD = `bot:<account_id>`.
- پنل فقط از طریق `telegram.admin_bot_account_id` یا دقیقاً یک حساب فعال با
  label = `manager-bot` به ربات وصل می‌شود. انتخاب «اولین ربات دیتابیس» حذف شد.
- توکن فقط با دستور خود مدیر در ترمینال ثبت می‌شود:

```bash
mpp add-account --platform telegram --label manager-bot --kind bot --token <TOKEN>
```

### جداسازی اعتبارنامه‌ها

| کنترل | نتیجه |
|---|---|
| دو جدول مستقل | `bots` و `platform_connections` |
| دو AAD مستقل | `bot:<id>` و `conn:telegram:<id>` |
| حذف session | `mpp logout <id> --confirm` فقط ردیف `platform_connections` را حذف می‌کند |
| حذف توکن | `mpp delete-bot-token <id> --confirm` فقط ردیف `bots` را حذف می‌کند |
| جابه‌جایی ciphertext | به‌دلیل AAD شکست می‌خورد |
| استخراج از پنل | هیچ دستور پنل توکن/session را برنمی‌گرداند؛ `/accounts` فقط وجود اعتبارنامه را نشان می‌دهد |
| Audit | همهٔ عملیات حساس با actor ثبت می‌شوند |

---

## ۳. تغییرات فایل‌ها

| فایل | تغییر |
|---|---|
| `mpp/database/models.py` | `Source.collector_account_id` (FK اختیاری) |
| `mpp/database/migrations.py` | مهاجرت v3، افزودن ستون و ایندکس، سازگار با دادهٔ قبلی |
| `mpp/config.py` | `admin_bot_account_id`، `collector_account_id`، `forward_fallback` |
| `mpp/security/store.py` | حذف مستقل session، `has_*`، `all_stored_secrets` برای redaction |
| `mpp/security/telethon_login.py` | **جدید:** ورود تعاملی Telethon و ساخت StringSession بدون لاگ |
| `mpp/security/key_escrow.py` | **جدید:** escrow کلید با scrypt + AES‑GCM؛ import با اعتبارسنجی دیتابیس |
| `scripts/windows/register_tasks.ps1` | principal همان کاربر DPAPI، `IgnoreNew`، حالت `-WhatIf` |
| `scripts/windows/unregister_tasks.ps1` | **جدید:** بازگشت تسک‌های ویندوز با `-WhatIf` |
| `mpp/logging_setup.py` | redaction رازهای ذخیره‌شده، regex توکن داخل URL و StringSession، `redact_text` |
| `mpp/app.py` | bind ثابت ربات مدیر، ثبت رازها در redaction، مالکیت Source، logout/delete، check دسترسی مقصد |
| `mpp/collectors/source_collector.py` | ساخت آداپتور از session رمزنگاری‌شدهٔ هر حساب، به‌ازای هر Source |
| `mpp/platforms/__init__.py` | حذف ساخت آداپتور user از env سراسری |
| `mpp/platforms/telegram_bot.py` | `check_source_access` برای Forward واقعی |
| `mpp/core/delivery_manager.py` | بررسی دسترسی منبع پیش از forward؛ `forward_fallback` = review/copy |
| `mpp/cli.py` | `login`، `accounts`، `logout`، `delete-bot-token`، `disable/enable-account`، `set-source-account`، `check-access`؛ الزام `--confirm` و audit |
| `mpp/admin/bot.py` | فعال/غیرفعال‌سازی حساب با allow-list و audit؛ redaction خطاها |
| `config/settings.example.toml` | مستندسازی گزینه‌های جدید |
| `tests/test_p0_account_separation.py` | **جدید:** ۱۴ تست P0 |

---

## ۴. رفتار Forward وقتی ربات منبع را نمی‌بیند

1. پیش از هر forward، `check_source_access` روی آداپتور حساب ارسال‌کننده اجرا می‌شود.
2. اگر `permitted` نبود:
   - `forward_fallback = "review"` (پیش‌فرض): تحویل به `needs_manager_review` می‌رود و هیچ پیامی ارسال نمی‌شود.
   - `forward_fallback = "copy"` (فقط با انتخاب صریح): مسیر کپی بدون attribution اجرا می‌شود.
3. دسترسی مقصد نیز همچنان قبل از هر ارسال با `check_permission` بررسی می‌شود؛
   `mpp check-access --source ... --destination ... --account-id ...` بررسی دستی و read-only می‌دهد.

---

## ۵. مهاجرت و بازگشت

- مهاجرت **افزایشی** است: فقط ستون `collector_account_id` و ایندکس اضافه می‌شود.
- ردیف‌های قبلی `NULL` می‌مانند و از `telegram.collector_account_id` استفاده می‌کنند.
- کد قدیمی (نسخهٔ قبل از P0) با دیتابیس v3 کار می‌کند چون ستون اضافی را نادیده می‌گیرد.
- بازگشت کامل:

```bash
# 1) توقف برنامه
# 2) بازگرداندن دیتابیس پیش از P0 (GLOBAL_STOP فعال می‌شود)
mpp restore backups/pre-p0-20261124-101236/database.enc
# 3) بازگشت کد
git checkout b29ded5
# 4) کلید همان بکاپ در data/keys/master.key است؛ روی همین ویندوز/کاربر قابل استفاده است
```

---

## ۶. وابستگی DPAPI و محدودیت بازیابی

- کلید مستر در `data/keys/master.key` با DPAPI محافظت می‌شود و به **همین کاربر ویندوز** گره خورده است.
- بکاپ رمزنگاری‌شده بدون این کلید قابل بازگشایی نیست.
- Restore روی همان کاربر/ماشین با موفقیت آزمایش شد (نسخهٔ نهایی: schema=3، integrity=ok، ۶ تحویل، و یک بکاپ ایمنی `pre-restore`).
- برای بازیابی روی ماشین/کاربر دیگر، escrow با passphrase پیاده شد:
  `mpp key-status`، `mpp key-export <path>` و `mpp key-import <path> --confirm`.
  `key-import` پیش از جایگزینی کلید با ciphertextهای موجود اعتبارسنجی می‌کند و کلید قبلی را
  به‌صورت `master.key.pre-import-<timestamp>.bak` نگه می‌دارد.

---

## ۷. تست‌ها

دستور:

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest
```

| گروه | تعداد | نتیجه |
|---|---:|---|
| تست‌های قبلی (Baseline) | 127 | ✅ سبز |
| تست‌های جدید P0/امنیتی | 22 | ✅ سبز |
| **مجموع** | **149** | **✅ 149 passed in 15.52s** |

پوشش تست‌های جدید: جداسازی logout/token، bind ثابت ربات مدیر، عدم انتخاب اولین ربات،
redaction راز ذخیره‌شده و StringSession، ذخیرهٔ رمزنگاری‌شدهٔ login، مالکیت Source و
session per-account، مهاجرت v3 بدون از دست رفتن داده، توقف Forward بدون دسترسی منبع،
Copy فقط با تنظیم صریح، و کنترل `--confirm`/Audit در CLI.

---

## ۸. ریسک‌های باقی‌مانده

1. `mpp login` فقط با Telethon جعلی تست شده؛ **ورود واقعی انجام نشده** و باید توسط صاحب حساب آزمایش شود.
2. هیچ ارسال واقعی، عضویت، تغییر مجوز یا Arm انجام نشده است.
3. اگر بیش از یک حساب فعال با label `manager-bot` وجود داشته باشد، پنل عمداً بالا نمی‌آید؛
   باید `admin_bot_account_id` را صریح تنظیم کرد.
4. تغییر مالکیت Source یا session تا راه‌اندازی مجدد برنامه در آداپتورهای cache‌شده اثر نمی‌گذارد.
5. `collector_account_id` تا وقتی برای Source یا config تنظیم نشود، Collector آن منبع را رد می‌کند (fail-closed).
6. Task Scheduler فقط با `-WhatIf` اعتبارسنجی شد؛ **هیچ تسکی روی ویندوز ثبت نشده** و باید با
   دستور مستند، توسط همان کاربر صاحب `master.key` ثبت شود.
7. escrow کلید پیاده شد اما passphrase واقعی هنوز ساخته/نگهداری نشده است؛ این کار باید در محیط امن انجام شود.
8. `mpp add-account --session` برای Telegram اکنون رد می‌شود؛ مسیر درست `mpp login` است.
