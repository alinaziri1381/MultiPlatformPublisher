# گزارش فاز ۱ — پیاده‌سازی هسته

**تاریخ:** 2026-11-23  
**وضعیت:** هسته‌ی پروژه پیاده‌سازی، اجرا و تست شد.

---

## ۱. نتیجه کلی

| مورد | نتیجه |
|---|---|
| تست‌ها | **۶۳ تست سبز** (`python -m pytest -q`) |
| Demo | **۳/۳ published** با Mock Adapter |
| اجرای زمان‌بند | تست‌شده با SIGTERM؛ توقف تمیز |
| بکاپ/Restore | تست‌شده؛ Restore با `GLOBAL_STOP` بالا می‌آید |
| CLI | ۲۰ فرمان فعال |
| دیتابیس | ۲۳ جدول، WAL، Foreign Keys، `busy_timeout=10000` |

---

## ۲. آنچه ساخته شد

| ماژول | وضعیت | توضیح |
|---|---|---|
| `database/` | ✅ | ۲۳ جدول، Migration نسخه‌بندی‌شده، SQLite WAL |
| `media/` | ✅ | ذخیره‌ی Content-Addressed با SHA-256، Dedup، Temp |
| `core/content_engine` | ✅ | Ingest یکتا، Dedup رسانه، Checkpoint |
| `core/routing_engine` | ✅ | تطبیق منبع با مقصد، پشتیبانی Story |
| `core/queue_manager` | ✅ | صف پایدار، TTL، Claim اتمی per-account |
| `core/delivery_manager` | ✅ | ماشین وضعیت، Formatter، Attempt، Retry |
| `core/scheduler` | ✅ | Per-Account Serial، Cross-Account Parallel، پنجره ۱۰–۲۲ |
| `core/state_manager` | ✅ | Recovery، `GLOBAL_STOP`، Audit |
| `core/formatter` | ✅ | طول کپشن، ابعاد، حجم، MIME؛ بدون تغییر معنا |
| `platforms/mock` | ✅ | FloodWait، Timeout، Permission، Failure |
| `platforms/telegram_bot` | ✅ | Bot API رسمی، Permission، 429 |
| `platforms/telegram_mtproto` | ✅ | Telethon (اختیاری) |
| `platforms/instagram` | ✅ | `BLOCKED_BY_STORAGE_POLICY` |
| `platforms/bale_rubika` | ✅ | غیرفعال تا تست زنده |
| `security/` | ✅ | DPAPI، AES-256-GCM، Mutex، Credential Store |
| `network/` | ✅ | Route Probe (فقط خواندنی)، Kill Switch |
| `admin/` | ✅ | ربات مدیر با دکمه‌ی Inline + پنل Tkinter |
| `backup/` | ✅ | بکاپ رمزنگاری‌شده + Retention |
| `collectors/links` | ✅ | کاتالوگ لینک؛ **بدون عضویت خودکار** |
| `contacts/` | ✅ | CRM دستی + خروجی ضد Formula Injection |
| `logging_setup` | ✅ | Rotating + Redaction |

---

## ۳. آنچه عمداً ساخته نشد

1. **عضویت خودکار در لینک‌ها** — نقض قوانین پلتفرم؛ جایگزین: کاتالوگ + عضویت دستی.
2. **استخراج شماره تلفن** — داده شخصی بدون رضایت؛ جایگزین: CRM دستی.
3. **پخش بار بین چند حساب** — دور زدن سقف هر حساب؛ جایگزین: یک حساب به ازای هر مالک.

---

## ۴. محدودیت‌های شناخته‌شده

- در نسخه ۱ برای هر پلتفرم **یک حساب Bot** پشتیبانی می‌شود.
- Instagram با سیاست Zero External Staging مسدود است؛ قابل رفع نیست مگر تغییر سیاست.
- Bale/Rubika تا تست زنده غیرفعال‌اند و Permission آن‌ها `unknown` است (Fail-Closed).
- MTProto در این محیط تست زنده نشده (حساب واقعی لازم است).
- DPAPI و Mutex ویندوز در Sandbox لینوکسی قابل اجرا نبودند؛ روی ویندوز با `python -m mpp doctor` بررسی شوند.
- ارسال آلبوم/چندرسانه‌ای در Telegram Bot API نسخه ۱ پیاده‌سازی نشده (فقط اولین رسانه).

---

## ۵. اجرا

```powershell
cd MultiPlatformPublisher
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m mpp init
python -m mpp demo --count 3 --image
python -m mpp run
```

---

## ۶. گام بعد

1. اجرای `python -m mpp doctor` روی ویندوز و پیوست خروجی.
2. تنظیم توکن تلگرام (رمزنگاری‌شده) و تست یک مقصد واقعی.
3. تست زنده Bale/Rubika و فعال‌سازی Toggle در صورت موفقیت.
4. فاز ۲: hardening، لاگ‌های عملیاتی، پایش ظرفیت.
