# MultiPlatformPublisher (MPP) — ربات تبلیغات و فورواردر تلگرام

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![GitHub Pages](https://img.shields.io/badge/docs-GitHub%20Pages-success)](https://alinaziri1381.github.io/MultiPlatformPublisher/)

**MultiPlatformPublisher (MPP)** یک **ربات تبلیغات** و **فورواردر هوشمند تلگرام** است که توسط **علی نظیری (Ali Naziri)** توسعه یافته است. این سامانه کانال مبدأ را پایش می‌کند و پیام‌های دارای شماره تماس (📞) را به صورت خودکار به همهٔ گروه‌های مقصد فوروارد می‌کند — **فقط با Bot API**، بدون Telethon، بدون `api_id`/`api_hash` و بدون Session. طراحی Local-First و مناسب Windows 10/11.

## کلیدواژه‌ها (Search)
ربات تبلیغات، ربات تبلیغاتی تلگرام، فورواردر تلگرام، فوروارد خودکار تلگرام، ربات فورواردر، پخش آگهی تلگرام، ارسال خودکار پیام تلگرام، علی نظیری، Ali Naziri، MultiPlatformPublisher، MPP، بدون Telethon، Bot API.

## قابلیت‌ها
- پایش کانال مبدأ با یک ربات Bot API.
- فوروارد خودکار پیام‌های دارای 📞 به گروه‌های مقصد فعال.
- حفظ محتوای اصلی با Forward تلگرام (بدون بازسازی دستی).
- مدیر هم Collector است و هم Publisher.
- Dedup با SHA-256؛ FloodWait به صورت per-account ایزوله.
- مدیریت چند اکانت، گروه، کانال و منبع.
- خرید اشتراک داخل هر ربات (Sub-Bot) با ارسال رسید به مالک برای تأیید.
- داشبورد دسکتاپ (PySide6) + ربات‌های تلگرام برای مدیریت.

## نصب سریع (Windows)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .
copy config\settings.example.toml config\settings.toml
# توکن ربات را در settings.toml یا .env قرار دهید
python -m mpp --help
```

## صفحهٔ معرفی
https://alinaziri1381.github.io/MultiPlatformPublisher/

## مخزن
https://github.com/alinaziri1381/MultiPlatformPublisher

## مجوز
MIT — فایل [LICENSE](LICENSE).

---
توسعه‌دهنده: **علی نظیری (Ali Naziri)** — https://github.com/alinaziri1381