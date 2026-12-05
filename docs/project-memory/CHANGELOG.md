# CHANGELOG — تاریخ تغییرات

قالب: [Keep a Changelog](https://keepachangelog.com/fa/1.1.0/) · نسخه‌گذاری: SemVer.
هر ورودی باید بگوید **چرا**، نه فقط **چه**. مقدار Secret هرگز اینجا نمی‌آید.

---

## [Unreleased] — ۲۰۲۶-۱۲-۰۵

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
