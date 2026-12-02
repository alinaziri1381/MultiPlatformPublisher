# BUILD_NOTES

## این نسخه

- نسخهٔ اسکیمای دیتابیس: **21** (مهاجرت جدید: `last_expiry_reminder_date` روی `customers`).
- تست‌ها: `pytest -q` → همه سبز (بدون تماس واقعی با تلگرام).
- ruff روی فایل‌های تغییرکرده: پاک (هشدارهای قدیمی خارج از این تغییرات جدا هستند).

## تغییرات این دور

| فایل | تغییر |
| --- | --- |
| `mpp/cli.py` | افزودن `mpp studio` برای اجرای اپ دسکتاپ مستقل (PySide6 به‌صورت lazy import). |
| `pyproject.toml` + `requirements.txt` | افزودن extra اختیاری `studio` و `PySide6>=6.7` تا نصب تازه هم اپ را اجرا کند. |
| `README.md` | مستندسازی MPP Studio و به‌روزرسانی آمار CLI/تست/جدول‌ها/اسکیما. |
| `mpp/core/text_transform.py` | سرویس خالص بازنویسی متن: جایگزینی `@source`/`t.me/source` با هویت مقصد، حذف شمارهٔ موبایل، حذف کلمات ممنوعه. |
| `mpp/core/delivery_manager.py` | اعمال سیاست متن روی کپی هر مقصد (دیتابیس و پیام اصلی دست‌نخورده). |
| `mpp/ui_preferences.py` | کلیدهای `rewrite_source_links`، `strip_phone_numbers`، `banned_words`. |
| `mpp/admin/desktop.py` | چک‌باکس‌ها و فیلد کلمات ممنوعه در تب برندینگ. |
| `mpp/app.py` | `send_expiry_reminders`: پیام ۳ روز و ۱ روز مانده به انقضا به تلگرام مشتری، یک بار در روز. |
| `mpp/database/models.py` + `migrations.py` | ستون `last_expiry_reminder_date` و مهاجرت v21. |
| `tests/test_text_transform_and_expiry.py` | تست‌های سرویس متن و یادآور انقضا. |
| `ARCHITECTURE.md` | نقشهٔ لایه‌ها و جریان داده. |

## بیلد و نصب (ویندوز)

```bash
# 1) بستن نمونهٔ در حال اجرا
.venv/Scripts/python.exe logs/close_stale_gui.py

# 2) بیلد برنامه
.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean packaging/mpp.spec

# 3) ساخت اینستالر تک‌فایلی
.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name MPP-Setup-3.0.0 --distpath dist --workpath build/installer \
  --add-data "dist/MPP;payload" packaging/installer.py

# 4) بکاپ داده و نصب سایلنت (دیتابیس و settings حفظ می‌شوند)
cp -r "$LOCALAPPDATA/MultiPlatformPublisher/data" "logs/data-backup-$(date +%Y%m%d-%H%M%S)"
./dist/MPP-Setup-3.0.0.exe --silent --no-shortcuts --dir "$LOCALAPPDATA/MultiPlatformPublisher"

# 5) اجرا
"$LOCALAPPDATA/MultiPlatformPublisher/MultiPlatformPublisher.exe"
```

مهاجرت‌ها در اولین اجرا خودکار اعمال می‌شوند. بکاپ دستی مرحلهٔ ۴ قبل از نصب انجام
می‌شود؛ برای مهاجرت روی دیتابیس موجود، فایل `data/mpp.db` را همیشه جدا نگه دارید.

## راه‌اندازی سریع

1. `config/settings.toml`: توکن ربات مدیر، `admin_ids`، `bot_enabled=true`،
   `mock_mode=false`.
2. در ربات `/start` → کنترل‌پنل مدیریت کل.
3. «تعرفه‌ها» → قیمت/سقف/سهمیه را ویرایش کنید.
4. «کانال اجباری» → کانال و ربات بررسی‌کننده را تنظیم و «بررسی همه» را بزنید.
5. برای فعال‌کردن بازنویسی متن: دسکتاپ → ظاهر و برندینگ → گزینه‌های سیاست متن.

## محدودیت‌ها

- تست‌ها Bot API جعلی دارند؛ ارسال واقعی نیاز به توکن و شبکه دارد.
- یادآور انقضا فقط وقتی ارسال می‌شود که مشتری قبلاً ربات را استارت کرده باشد.
- `MPP_DASHBOARD_SHOW_TOKEN=1` تنها راه چاپ توکن کنسول است (پیش‌فرض خاموش).
- پنجرهٔ گرافیکی Tkinter در این دور چشم‌ای بررسی نشد؛ HTML کنسول تست شد.
- MPP Studio با اسکرین‌شات واقعی بررسی شد؛ ظاهر و خروج آن تست شده است.
