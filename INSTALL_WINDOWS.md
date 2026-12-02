# نصب و اجرای MultiPlatformPublisher v3 روی Windows

این بستهٔ نهایی شامل سورس کامل، تست‌ها، مستندات و اسکریپت‌های ویندوز است.  
هیچ توکن، کلید رمزنگاری یا دادهٔ محرمانه داخل بسته قرار ندارد.

## ۱. پیش‌نیازها
- Windows 10/11
- Python 3.11 یا بالاتر
- PowerShell 5.1
- دسترسی اینترنت برای نصب وابستگی‌ها و تماس با Telegram Bot API

## ۲. استخراج پروژه
مثلاً:

```powershell
Expand-Archive -Path .\MultiPlatformPublisher-v3.0.0-final.zip -DestinationPath C:\Tools\MultiPlatformPublisher
cd C:\Tools\MultiPlatformPublisher\MultiPlatformPublisher
```

## ۳. ساخت محیط مجازی و نصب
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

## ۴. راه‌اندازی اولیه
```powershell
python -m mpp init
```

این دستور پوشهٔ `data/`، کلید رمزنگاری محلی و تنظیمات پیش‌فرض را می‌سازد.

## ۵. تنظیم مدیر و ربات
فایل `config\settings.toml` را باز کنید و شناسهٔ عددی خود را قرار دهید:

```toml
[telegram]
admin_ids = [248157325]
bot_enabled = false
```

توکن ربات را فقط به‌صورت محلی و مخفی وارد کنید:

```powershell
python -m mpp add-account --platform telegram --label alinaziribot --kind bot
```

سپس در `config\settings.toml`:

```toml
[telegram]
bot_enabled = true
```

## ۶. افزودن منبع و مقاصد
```powershell
python -m mpp add-source --external-id @source_channel
python -m mpp add-destination --external-id @dest_group
```

### افزودن گروه‌ها از Export رسمی Telegram Desktop
در Telegram Desktop: Settings → Advanced → Export Telegram data، تیک «Chat list» را بزنید،
فرمت JSON را انتخاب کنید و فایل `result.json` را در کنار همین راهنما بگذارید. سپس:

```powershell
python -m mpp import-destinations --from .\result.json            # فقط فهرست (بدون تغییر)
python -m mpp import-destinations --from .\result.json --apply    # ساخت مقاصد
```

فقط گروه‌ها و کانال‌ها اضافه می‌شوند؛ گفت‌وگوهای شخصی و Saved Messages نادیده گرفته می‌شوند.
شناسه‌ها به شکل Bot API ساخته می‌شوند: سوپرگروه/کانال با پیشوند `-100` و گروه معمولی با `-`.

### اگر دسترسی به api.telegram.org مسدود است (پروکسی)
پروکسی MTProto تلگرام برای این برنامه کار نمی‌کند؛ Bot API یک درخواست HTTPS ساده است و به **SOCKS5** یا **HTTP/HTTPS** نیاز دارد.

یک‌بار در `config\settings.toml` تنظیم کنید:
```toml
[telegram]
proxy_url = "socks5://127.0.0.1:1080"   # یا "http://127.0.0.1:8080"
```
یا بدون تغییر فایل، فقط برای همان ترمینال:
```powershell
$env:MPP_TELEGRAM_PROXY = "socks5://127.0.0.1:1080"
```
`MPP_TELEGRAM_PROXY` بر مقدار فایل اولویت دارد. برای پروکسی با رمز: `socks5://user:pass@host:port`.
خالی گذاشتن مقدار یعنی اتصال مستقیم (رفتار قبلی). اگر آدرس اشتباه باشد، در لاگ یک خط `telegram proxy configuration is invalid` می‌بینید و برنامه بدون پروکسی ادامه می‌دهد.

## ۷. بررسی دسترسی و پیش‌نمایش
```powershell
python -m mpp check-access
python -m mpp dry-run
```

## ۸. تست‌ها
```powershell
python -m pytest
```

انتظار: همهٔ تست‌ها سبز

## ۹. اجرای برنامه
برای اجرای دستی:

```powershell
python -m mpp run
```

برای ثبت خودکار در Task Scheduler (همان کاربر ویندوزی که `data\keys\master.key` را ساخته):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1 -WhatIf
powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1
```

## ۱۰. نکات امنیتی
- توکن را در چت، ایمیل یا فایل‌های گزارش قرار ندهید.
- `config\settings.toml` را commit نکنید.
- `data\` و `backups\` محرمانه هستند.
- انتشار واقعی فقط پس از بررسی `dry-run` و دستور `python -m mpp arm` فعال می‌شود.
