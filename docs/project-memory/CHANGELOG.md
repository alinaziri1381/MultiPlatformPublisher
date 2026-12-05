# CHANGELOG — تاریخ تغییرات

قالب: [Keep a Changelog](https://keepachangelog.com/fa/1.1.0/) · نسخه‌گذاری: SemVer.
هر ورودی باید بگوید **چرا**، نه فقط **چه**. مقدار Secret هرگز اینجا نمی‌آید.

---

## [Unreleased] — ۲۰۲۶-۱۲-۰۵

### Added — خرید درون هر ربات، رسید برای مالک، تایید از همان ربات

- **مشتری برای خرید لازم نیست به `@Alinazirii` پیام بدهد.** هر پلن در صفحهٔ تعرفه‌ها
  یک دکمهٔ `sb:buy:<کد پلن>` شد؛ با زدنش شمارهٔ کارت، صاحب حساب، مبلغ و ظرفیت/مدت
  از تنظیمات واقعی خوانده می‌شود و همان چت «منتظر رسید» علامت می‌خورد. دلیل: تا پیش
  از این، همهٔ ربات‌ها فقط لینک پشتیبانی می‌دادند و فروش بیرون از ربات انجام می‌شد.
- عکس بعدی همان چت **خصوصی** (عکس گروه هرگز رسید حساب نمی‌شود) به‌عنوان رسید در
  `payment_receipts` با وضعیت `pending` ثبت و به‌صورت کارت همراه دکمه‌های «✅ تایید»
  و «❌ رد» به مالک فرستاده می‌شود (`AdminBot.send_receipt_card`، با نسخهٔ متنی اگر
  تلگرام عکس را رد کند). رسید تکراری تا تعیین وضعیت رسید قبلی رد می‌شود.
- ستون `source_account_id` (مهاجرت ۲۴) و `SubBotService.send_to` کاری می‌کنند که
  پیام تایید/رد از **همان رباتی** برود که مشتری در آن خرید کرده؛ اگر آن ربات پیام
  ندهد، ربات مدیر جایگزین است. دلیل: مشتری ربات زیرمجموعه ممکن است هرگز ربات مدیر
  را باز نکرده باشد.
- **تست:** `ruff check mpp tests scripts` سبز؛ `pytest tests/test_subbot_purchase.py
  tests/test_payment_flow.py tests/test_sub_bots.py` → **48 passed** (`exit 0`).
  در تلگرام واقعی دیده نشده؛ نیاز به بیلد تازهٔ اپ → K-045 و T-050.

### Added — مرکز برند شخصی (هاب)

- **`/start` اکنون هاب برند را باز می‌کند، نه قیف اشتراک را.** دلیل: صفحهٔ اول باید
  هویت مالک (رزومه، نمونه‌کار، محصولات، سفارش پروژه) باشد؛ پنل فوروارد یک مقصد
  *داخل* این منو است، پس هیچ کاربری با `/start` وارد انبوردینگ نمی‌شود. تصمیمِ
  «چه کسی پنل دارد» با `PaymentService.find_customer` فقط خوانده می‌شود تا بازکردن
  `/start` هیچ مشتری تازه‌ای نسازد.
- `mpp/hub/` (models, service, ui, takhfifan): جدول‌های مستقل هاب و صفحه‌های فارسی
  آن. مرز صریح است: هاب صف، مقصد، اعتبار و جریان ارسال را صدا نمی‌زند و موتور
  فوروارد هم هیچ صفحهٔ برند را رندر نمی‌کند.
- مهاجرت‌های `25` تا `28` (`SCHEMA_VERSION = 28`) فقط افزودنی‌اند و با `checkfirst`
  اجرا می‌شوند؛ هیچ سطر یا ستونی بازنویسی نمی‌شود.
- `docs/HUB_BRAND_BOT_FA.md` و `scripts/verify_hub_migration.py` برای مستندسازی و
  بررسی مهاجرت.
- فید تخفیفان با شمارندهٔ مستقل و کلید اعلان جدا برای هر کاربر.

### Fixed — تونل

- **نصب یک‌کلیکی هستهٔ تونل هیچ‌وقت موفق نمی‌شد (K-047).** `os.replace` یک rename
  است و ویندوز rename بین درایوها را نمی‌پذیرد؛ دانلود در `%TEMP%` روی C: است و
  پروژه روی E:، پس نصب با `WinError 17` برمی‌گشت و ربات بدون تونل می‌ماند. حالا در
  صورت شکست rename، فایل با `shutil.copy2` کپی می‌شود. تست:
  `tests/test_core_install.py` → **5 passed**؛ نصب واقعی: Xray 26.11.9 در
  `tools/xray/xray.exe` و `getMe @alinaziribot` پشت همان تونل موفق شد.
- **xhttp route از دست می‌رفت.** `path`/`host`/`mode`/`extra` یک لینک xhttp نادیده
  گرفته می‌شد، پس هستهٔ Xray با مسیر خالی وصل می‌شد، سرور Session را می‌بست و اپ
  فقط می‌توانست بگوید «تونل در دسترس نیست». اکنون تنظیمات هر ترانسپورت از خود لینک
  ساخته می‌شود و `ss` هم برچسب `#name` را داخل endpoint نگه نمی‌دارد.
- **K-035 بسته شد:** نقل‌قول داخلی f-string در `tests/test_tunnel_stream_settings.py`
  به متغیر میانی منتقل شد، چون روی Python 3.11/3.12 سینتکس نامعتبر است و
  `ruff check .` را قرمز می‌کرد.

### Changed — تست

- `tests/conftest.py` پنجرهٔ Tk تست‌های دسکتاپ را فوراً `withdraw` می‌کند تا هر اجرای
  تست پنجره روی صفحهٔ مالک باز نکند.
- تست‌های قیف اشتراک (`test_admin_bot`, `test_control_panel`, `test_identity_login_ux`,
  `test_payment_flow`) مسیر `/start` را مستقیم روی `control_panel.start` صدا می‌زنند،
  چون `/start` دیگر مال هاب است.

### Tests — نتیجهٔ واقعی این دور (۲۰۲۶-۱۲-۰۵)

- `pytest tests/test_tunnel_stream_settings.py tests/test_tunnel_xhttp.py` → **19 passed**، `exit 0`.
- `pytest tests/test_admin_bot.py -v` → **19 passed in 530.79s**، `exit 0`.
- `pytest tests/test_hub.py tests/test_hub_brand.py tests/test_control_panel.py tests/test_identity_login_ux.py tests/test_payment_flow.py` → **77 passed in 786.38s**، `exit 0`.
- `ruff check .` → **All checks passed**، `exit 0`.
- `scan_secrets.py --worktree / --staged / --history` → پاک؛ هر سه Commit با hook سبز.

### Tests — اجرای کامل سوم پس از رفع K-043/K-044 (۲۰۲۶-۱۲-۰۵)

- `pytest tests -v --tb=short -o addopts=""` — **847 passed in 225.33s، `exit 0`**.
  این اولین اجرای کاملی است که هم شکست دسکتاپ و هم crash بومی در آن رخ نداد؛
  ۲۲۵ ثانیه در برابر ۲۵۸ ثانیهٔ اجرای پیشین، چون تست‌های پرداخت دیگر منتظر شبکه نمی‌مانند.
- `pytest tests/test_payment_flow.py tests/test_desktop_obsidian.py -v` → **23 passed
  in 8.95s، `exit 0`** (شاهد مستقیم رفع K-043).
- `ruff check .` → **All checks passed، `exit 0`**.
- `pytest tests` (کل مجموعه) — **اجرای اول این دور: `exit 3`**. یک تست بستن پنجرهٔ دسکتاپ زیر بار
  کند شد (assert روی thread وضعیت) و سپس فرآیند با `Windows fatal exception: code 0x80000003`
  در thread باقی‌ماندهٔ `_status_loop` از بین رفت. علت: `close()` فقط ۲ ثانیه join می‌کند
  (K-044) و تست پرداخت در همان لحظه تماس واقعی شبکه می‌زند (K-043).
- `pytest tests -v --tb=line` — **اجرای دوم: 847 passed in 258.18s، `exit 0`**.
- `pytest tests --collect-only -q` — **847 tests collected in 0.35s**. عدد Badge README
  (`tests-847 passing`) از قبل همین بود، پس عدد تغییر نکرد؛ Badge فقط با نتیجهٔ اجرای
  دوم تأیید شد (هر ۸۴۷ تست پاس شدند).
- **تفکیک عدد و تأیید T-041:** شمارش در commit `d69c746` (پیش از هاب) با worktree
  جداگانه **782** بود؛ چهار فایل تازه `test_hub.py` (۲۷)، `test_hub_brand.py` (۱۹)،
  `test_tunnel_stream_settings.py` (۱۵) و `test_tunnel_xhttp.py` (۴) جمعاً **۶۵** تست
  اضافه کردند: `782 + 65 = 847`. Badge از commit `0d3952f` همین ۸۴۷ را داشت، چون عدد
  آن زمان با فایل‌های هنوز commit‌نشدهٔ هاب اندازه‌گیری شده بود (سند همان Commit هم
  ۸۴۷ می‌گفت در حالی که درخت commit‌شده ۷۸۲ داشت — منشأ ابهام). پس عدد واقعی و Badge
  یکی‌اند و تغییر عدد لازم نبود؛ **T-041 با این اندازه‌گیری بسته شد.**

### Fixed — پایداری مجموعهٔ تست (K-043 / K-044)

- **K-043 بسته شد: تست‌های پرداخت دیگر تماس واقعی تلگرام نمی‌زنند.** `_bot()` در
  `tests/test_payment_flow.py` حالا `bot.membership.check` را stub می‌کند (همان
  قراردادی که `tests/test_hub.py` و `tests/test_hub_brand.py` دارند). دلیل: توکن جعلی
  `"token"` هر تماس `getChatMember` را تا timeout بلوکه می‌کرد و اجرای کامل مجموعه را
  کند و وابسته به شبکه می‌ساخت؛ سیاست کانال در تست‌ها با `app.onboarding` بررسی
  می‌شود، پس دروازهٔ خودِ تلگرام پوشش تستی لازم ندارد. شاهد: فایل‌های
  `test_payment_flow.py` + `test_desktop_obsidian.py` با هم **23 passed in 8.95s**
  (قبلاً همین مسیر دقیقه‌ها طول می‌کشید).
- **K-044 بسته شد: `DesktopApp.close()` thread وضعیت را از دست نمی‌دهد.** یک snapshot
  می‌توانست تا ۵ ثانیه در busy-wait قفل نوشتن SQLite بماند، ولی تابع فقط ۲ ثانیه join
  می‌کرد؛ نتیجه: تست بستن پنجره زیر بار مجموعه شکست می‌خورد و thread باقی‌مانده باعث
  crash بومی `0x80000003` در اجرای کامل شد. اکنون بودجهٔ join مقدار نام‌دار
  `CLOSE_JOIN_SECONDS = 10.0` است (فقط در shutdown، نه در حلقهٔ UI)،
  `_status_loop` پیش از گذاشتن snapshot تازه پرچم توقف را می‌خواند، و اگر thread باز هم
  زنده بماند هشدار لاگ می‌شود به‌جای اینکه خطای نهایی شود.

### Security

- **لایهٔ امنیتی انتشار GitHub اضافه شد.** پیش از این هیچ اسکن خودکار Secret و هیچ سند
  مدیریت Secret در مخزن نبود؛ تنها `.gitignore` وجود داشت که فقط جلوی commit بعدی را
  می‌گیرد. اکنون اسکنر بدون‌وابستگی `scripts/security/scan_secrets.py` سه حالت
  (work tree / staged / history) دارد، در pre-commit hook و CI اجرا می‌شود و مقدار
  Secret را چاپ نمی‌کند.
- **`.gitignore` سخت‌گیرانه‌تر شد** و پوشه‌های `secrets/`, `credentials/`, `private/`,
  `private-config/`, `sessions/`, `runtime-data/`, `customer-data/`, `reports/`,
  `subscriptions/`, `nodes/` و الگوهای کلید/توکن/کانفیگ را پوشش می‌دهد.
  دلیل اهمیت `reports/`: در درخت کاری فایل‌های واقعی گزارش گروه‌ها و `chat_id` وجود داشت
  که نباید هرگز منتشر شود.
- **`.env.example`** یک هشدار امنیتی صریح گرفت؛ مقادیر عمداً خالی ماندند چون
  `mpp.config.load_env` مقدار خالی را «تنظیم‌نشده» می‌خواند و Placeholder غیرخالی مثل
  `YOUR_BOT_TOKEN` به‌عنوان اعتبارنامهٔ واقعی خوانده می‌شد.
- **`.gitleaks.toml`** با allowlist باریک (فقط مقادیر جعلی مستند تلگرام و Placeholderهای
  `sk-test`/`sk-fake`) اضافه شد؛ هیچ پوشه‌ای به‌طور کامل مستثنا نشد.
- **`SECURITY.md`** و **`docs/security/SECRET_MANAGEMENT.md`**: مرز مخزن عمومی، فهرست
  متغیرها فقط با نام و محل تنظیم، رویهٔ چرخش، و رویهٔ پاسخ به حادثه.

### Added — Permanent agent memory

- `AGENTS.md` در ریشه: پروتکل اجباری شروع/پایان کار برای هر Agent، مرجع حقیقت،
  وضعیت‌های مجاز قابلیت و چک‌لیست ۹ مرحله‌ای انتشار.
- `docs/project-memory/`: `PROJECT_CONTEXT`, `CURRENT_STATE`, `ARCHITECTURE_DECISIONS`,
  `APPROVED_REQUIREMENTS`, `PENDING_TASKS`, `KNOWN_ISSUES`, `CHANGELOG`.
- `docs/architecture/`: نمای کلی، Hybrid Always-On، زیرساخت Cloudflare، موتور اجرای
  ویندوز، صف و بازیابی، معماری امنیت.
- `docs/operations/`: استقرار، بکاپ و بازیابی، عیب‌یابی.
- `.gitattributes`: قواعد LF/CRLF، فایل‌های باینری و نشانه‌گذاری Linguist.

### Documentation — وضعیت واقعی ثبت‌شده

- **ADR-004 (Hybrid Always-On) به‌عنوان تصمیم تأییدشده ثبت شد، اما وضعیت پیاده‌سازی
  `PLANNED` است.** بررسی کد در این تاریخ هیچ Cloudflare/Worker/Wrangler، Heartbeat یا
  صف مشترک Cloud↔Windows نشان نداد. ثبت صادقانهٔ این تفاوت، هدف اصلی این تغییر است.

### Tests

- `python -m pytest tests -q` — نتیجهٔ اجرا در `CURRENT_STATE.md` ثبت شده است.
- `python scripts/security/scan_secrets.py --worktree` — تنها ۵ مورد، همه در فایل‌های تست
  و با مقادیر جعلی استاندارد تلگرام؛ پس از allowlist دقیق، پاک.
- `python scripts/security/scan_secrets.py --history` — ۲۷ commit، ۴۹۸ blob؛ هیچ
  `.env`، Session، کلید، دیتابیس یا بکاپی هرگز commit نشده بود.

### Not published (به دلیل ریسک امنیتی)

- `reports/*` (نام گروه‌های واقعی و `chat_id`)، `data/`, `logs/`, `backups/`, `archive/`,
  `_pre_fix_snapshot_*`, `build/`, `dist/`, بستهٔ ZIP نسخه.
- ماژول هاب و ۱۲ فایل تغییرکردهٔ کار در جریان مالک: **حفظ شد، منتشر نشد** (T-001, T-002).

---

<!--
## [3.0.0] — تاریخ
### Added / Changed / Fixed / Security
-->

## قالب افزودن ورودی

```markdown
## [Unreleased] — YYYY-MM-DD

### Added
- **چه چیزی.** چرا لازم بود و چه اثری دارد.

### Security
- ...

### Tests
- فرمان اجراشده — نتیجهٔ واقعی.
```
