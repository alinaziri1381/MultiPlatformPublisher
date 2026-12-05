# استقرار (Deployment)

این سند نمای کلی است و از تکرار جزئیات پرهیز می‌کند. مرجع گام‌به‌گام:

- نصب ویندوز: [`INSTALL_WINDOWS.md`](../../INSTALL_WINDOWS.md)
- نصب و راه‌اندازی تفصیلی: [`docs/ADVANCED_FA.md`](../ADVANCED_FA.md) بندهای ۲ و ۳
- عملیات روزانه: [`docs/RUNBOOK.md`](../RUNBOOK.md)

## ۱. استقرار محلی (امروز، `TESTED`)

```powershell
# ۱) نصب
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1

# ۲) آماده‌سازی: تنظیمات، دیتابیس، کلید امنیتی
python -m mpp init

# ۳) آزمون کامل بدون ارسال واقعی
python -m mpp demo --count 3 --image

# ۴) اجرای واقعی (پس از اتصال ربات)
python -m mpp run
```

پیش از اولین اجرای واقعی:

- ربات مدیر در کانال مبدأ و گروه‌های مقصد **ادمین** باشد.
- `config/settings.toml` محلی تنظیم شود (این فایل git-ignored است).
- توکن فقط در `.env` یا پنل؛ هرگز در خط فرمان یا فایل tracked.
- اولین اجرا با تأیید صریح مدیر (Runbook بند ۸).

## ۲. CI (امروز، `TESTED`)

`.github/workflows/ci.yml` روی `windows-latest`:

1. `python -m compileall -q mpp tests`
2. `python -m ruff check .`
3. `python -m pytest tests -q`

`.github/workflows/secret-scan.yml` روی `ubuntu-latest`:

1. اسکن درخت کاری
2. اسکن کل تاریخچه

## ۳. استقرار لایهٔ Cloud (`PLANNED`)

هیچ استقرار ابری وجود ندارد. پیش از هر استقرار:

- [ ] تأیید مالک برای سرویس (T-010)
- [ ] `wrangler dev` محلی سبز
- [ ] تست احراز موتور و رد درخواست بدون امضا
- [ ] بازرسی نبود Secret در build
- [ ] تنظیم Secretها با `wrangler secret put` (نه در فایل)
- [ ] ثبت نتیجه در `CHANGELOG.md` و `CURRENT_STATE.md`

جزئیات: [`docs/architecture/cloudflare-infrastructure.md`](../architecture/cloudflare-infrastructure.md)

## ۴. چک‌لیست پیش از انتشار کد در GitHub

```bash
git remote -v && git branch --show-current
git status --porcelain -uall
python scripts/security/scan_secrets.py --staged
git diff --cached
python -m pytest tests -q
```

۹ مرحلهٔ کامل: [`AGENTS.md`](../../AGENTS.md) بند ۶.
