# MultiPlatformPublisher v3.0 (نسخه نهایی ویندوز بومی)

سامانه‌ی **محلی و مقیاس‌پذیر** برای پایش کانال مبدأ با **یک ربات Telegram Bot API** و فوروارد خودکار پیام‌های دارای ایموجی 📞 به همهٔ گروه‌های مقصد فعال — **بدون حساب شخصی، Telethon، api_id/api_hash یا Session**. رباتManager هم Collector است و هم Publisher؛ محتوای اصلی با Forward تلگرام و بدون بازسازی دستی حفظ می‌شود.

- **Local-First & Zero External Staging:** تمام رسانه‌ها با Dedup مبتنی بر `SHA-256` روی دیسک محلی ذخیره می‌شوند؛ هیچ فایل، لینک توکن یا پورت عمومی به بیرون باز نمی‌شود.
- **Strict Formatter Contract:** بدون بازنویسی هوش مصنوعی، بدون کوتاه‌سازی خاموش کپشن؛ Forward اصلی متن/کپشن/فرمت/رسانه/آلبوم را حفظ می‌کند. فیلتر انتشار فقط وجود 📞 در متن یا کپشن است.
- **Collector مبتنی بر Bot API:** ربات ادمین کانال، `channel_post` را با Long Polling می‌گیرد؛ آپدیت‌ها قبل از تأیید Offset در جدول `telegram_updates` ذخیره می‌شوند و آلبوم‌ها با `media_group_id` گروه‌بندی می‌شوند.
- **Strict Fixed Mapping & Account-Scoped FloodWait:** هر مقصد دقیقاً به یک اکانت اختصاصی متصل است (سریال در هر اکانت، موازی بین اکانت‌ها)؛ خطای `429 FloodWait` فقط صف همان اکانت را متوقف می‌کند.
- **ایمنی قطعی در برابر تکرار پیام:** وضعیت `unknown_result` هرگز به‌صورت خودکار تکرار نمی‌شود؛ تعیین تکلیف فقط با تصمیم صریح مدیر (`resolve-unknown` / ربات مدیر / داشبورد وب) انجام شده و در `AuditLog` ثبت می‌گردد.

---

## ۱. پیش‌نیازها و نصب بومی ویندوز ۱۰/۱۱

| مورد | نسخه |
|---|---|
| سیستم‌عامل | Windows 10 / 11 (بومی؛ بدون WSL2 و بدون Docker) — قابل اجرا روی Linux/macOS جهت توسعه |
| Python | 3.11 یا بالاتر (64-bit) |
| فضای دیسک | حداقل ۵ گیگابایت آزاد |

### نصب یک‌کلیکی روی ویندوز (PowerShell):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
# اختیاری: ثبت تسک‌های خودکار در Windows Task Scheduler (اجرای موتور در لاگین + بکاپ روزانه ساعت ۰۹:۳۰)
powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1
```

### نصب دستی:
```powershell
cd MultiPlatformPublisher
py -3 -m venv .venv
.venv\Scripts\activate
pip install -e ".[full]"
```

---

## ۲. شروع سریع، شبیه‌سازی مقیاس بالا و مرکز عملیات وب

```powershell
python -m mpp init
python -m mpp demo --count 3 --image
python -m mpp demo --count 1 --album 3
python -m mpp simulate --accounts 4 --destinations 300 --messages 15
python -m mpp capacity --posts 15
python -m mpp dashboard --host 127.0.0.1 --port 8765
```

- **مرکز فرماندهی وب فارسی (`dashboard`):** رابط راست‌به‌چپ تاریک روی `127.0.0.1:8765` با توکن امنیتی نشست (`X-MPP-Token`)، نمودار وضعیت تحویل‌ها، تحلیل زنده ظرفیت و گلوگاه نگاشت ثابت، تأیید/رد موارد بررسی، تعیین تکلیف ایمن `unknown_result`، کلید توقف سراسری (`GLOBAL_STOP`)، بکاپ فوری و دفتر ممیزی.
- **اجرای ۲۴/۷:** به‌صورت پیش‌فرض `window_enabled=false` است؛ دسته‌های ۵تایی، ۱۵ ثانیه بین ارسال‌ها و ۶۰ ثانیه بین دسته‌ها برای رعایت محدودیت گروه‌ها حفظ می‌شود.

---

## ۳. مرجع فرمان‌های اصلی CLI

فهرست کامل ۸۶ زیرفرمان با `python -m mpp --help` در دسترس است؛ جدول زیر فرمان‌های روزمره را پوشش می‌دهد.

| فرمان | کاربرد |
|---|---|
| `python -m mpp init` | ساخت تنظیمات، دیتابیس SQLite WAL، کلید DPAPI و موجودیت‌های پیش‌فرض |
| `python -m mpp demo [--count N] [--image] [--album K]` | اجرای کامل چرخه آزمایشی (تک‌پیام، تصویر، یا آلبوم چندرسانه‌ای) |
| `python -m mpp simulate --accounts 4 --destinations 300 --messages 15` | شبیه‌سازی مقیاس واقعی (۴۵۰۰+ تحویل موازی) و گزارش توان موتور |
| `python -m mpp capacity [--destinations N] [--posts 15] [--json]` | تحلیل دقیق ظرفیت پنجره روزانه و گلوگاه نگاشت ثابت اکانت‌ها |
| `python -m mpp run --confirm-live` | اجرای دائمی زمان‌بند، ربات تلگرام مدیر، حلقه نگهداری و بکاپ خودکار. بدون `--confirm-live` در حالت واقعی، صفر ارسال و صفر پولینگ انجام می‌شود |
| `python -m mpp dashboard [--host 127.0.0.1] [--port 8765]` | اجرای مرکز عملیات وب فارسی (محلی + خروجی Prometheus در `/metrics`) |
| `python -m mpp gui` | پنل اضطراری آفلاین ویندوز (Tkinter) برای مواقع قطعی تلگرام |
| `python -m mpp studio` | اجرای اپ دسکتاپ مستقل MPP Studio (PySide6) |
| `python -m mpp status` | خلاصه فارسی وضعیت سامانه، نرخ انتشار، تخمین تخلیه و هشدارها |
| `python -m mpp metrics [--hours 24]` | نمایش متریک‌های تجمیعی و هشدارهای عملیاتی |
| `python -m mpp doctor` | عیب‌یابی محیط، حالت `WAL`، کلید رمزنگاری، فضای دیسک و آداپتورها |
| `python -m mpp review [--limit 20]` | فهرست تحویل‌های `needs_manager_review` |
| `python -m mpp approve <delivery_id>` | تأیید مدیر و بازگرداندن تحویل به صف |
| `python -m mpp reject <delivery_id>` | رد و توقف دائمی تحویل |
| `python -m mpp unknown [--limit 50]` | فهرست تحویل‌های با نتیجه نامشخص (`unknown_result`) |
| `python -m mpp resolve-unknown <id> --decision {confirmed_sent,confirmed_not_sent,stop}` | تعیین تکلیف قطعی و ممیزی‌شده برای `unknown_result` توسط مدیر |
| `python -m mpp dry-run <message_id>` | پیش‌نمایش مسیریابی و قواعد Formatter بدون هیچ تماس شبکه‌ای |
| `python -m mpp add-source ...` | افزودن کانال/گروه منبع متعلق به شما |
| `python -m mpp sources` | فهرست منابع و وضعیت مجوز |
| `python -m mpp gaps [--limit 50]` | نمایش شکاف‌های تشخیص‌داده‌شده در شماره پیام‌های متوالی منابع |
| `python -m mpp add-account --platform ... --kind bot --token ...` | افزودن حساب ربات و ذخیرهٔ رمزنگاری‌شدهٔ توکن (`AES-256-GCM`) |
| `python -m mpp accounts` | فهرست حساب‌ها و وجود توکن/Session (بدون نمایش راز) |
| `python -m mpp delete-bot-token <id> --confirm` | حذف توکن ربات با Audit (بدون Session شخصی) |
| `python -m mpp check-access --source ... --destination ... --account-id ...` | بررسی read-only دسترسی منبع/مقصد |
| `python -m mpp add-destination --account-id <id> ...` | افزودن مقصد با نگاشت ثابت به اکانت مشخص |
| `python -m mpp destinations` | فهرست مقصدها و اکانت‌های متصل |
| `python -m mpp enable-destination <id>` / `disable-destination <id>` | فعال/غیرفعال‌سازی فوری مقصد |
| `python -m mpp rules` / `add-rule ...` | مشاهده و تعریف قوانین سفارشی Formatter به ازای مقصد یا پلتفرم |
| `python -m mpp links [--limit 50]` | مشاهده لینک‌های تلگرامی کاتالوگ‌شده (با حفظ حروف بزرگ/کوچک توکن دعوت) |
| `python -m mpp add-contact ...` / `contacts` | دفترچه مخاطبین دستی با پشتیبانی پرچم مزاحم‌نشوید (`DNT`) |
| `python -m mpp export-contacts out.xlsx --format xlsx [--exclude-dnt]` | خروجی امن CSV/Excel (شماره تلفن با فرمت Text `@` + ضد Formula Injection) |
| `python -m mpp backup [--kind manual]` | تهیه بکاپ رمزنگاری‌شده `AES-256-GCM` با سیاست نگهداری روزانه/هفتگی |
| `python -m mpp restore <backup.enc>` | بازگردانی امن بکاپ با بکاپ ایمنی `pre-restore`؛ بالا آمدن تضمینی در `GLOBAL_STOP` |
| `python -m mpp key-status` | نمایش منبع کلید و fingerprint (بدون راز) |
| `python -m mpp key-export <path>` | escrow رمزگذاری‌شده با passphrase برای بازیابی روی ماشین دیگر |
| `python -m mpp key-import <path> --confirm` | بازگردانی کلید پس از اعتبارسنجی با ciphertextهای موجود |
| `python -m mpp audit [--limit 50]` | مشاهده دفتر ممیزی عملیات حساس (`AuditLog`) |
| `python -m mpp export-report report.html` | تولید گزارش اجرایی مستقل فارسی (HTML آفلاین قابل چاپ) |

---

## ۴. اتصال ربات واحد و راه‌اندازی واقعی

1. **ثبت تنها ربات مدیر (توکن رمزنگاری‌شده، بدون نمایش در لاگ):**
   ```powershell
   python -m mpp add-account --platform telegram --label alinaziribot --kind bot
   # ربات مدیر همین یکی است: @alinaziribot (برچسب قدیمی manager-bot هم پذیرفته می‌شود).
   # توکن به‌صورت پرسش مخفی (getpass) گرفته می‌شود و در history نمی‌ماند.
   ```
   همان ربات را در کانال مبدأ **ادمین** و در همهٔ گروه‌های مقصد **ادمین دارای مجوز ارسال** کنید. هیچ شماره، کد، 2FA، `api_id`، `api_hash` یا Session شخصی لازم نیست.
2. **فعال‌سازی در `config/settings.toml`:**
   ```toml
   [app]
   mock_mode = false

   [telegram]
   bot_enabled = true
   admin_bot_account_id = 1   # شناسهٔ حساب ربات مدیر (@alinaziribot)
   admin_ids = [123456789]    # فقط شناسه عددی مدیر پنل
   ```
   سپس `python -m mpp add-source --external-id @source-channel` و `python -m mpp add-destination --external-id @dest-group` (بدون نیاز به حساب شخصی).
3. **Kill Switch شبکه:** در حالت غیر Mock، مسیر IPهای دیتاسنتر تلگرام بررسی می‌شود و در صورت افتادن تونل VPN، انتشار تلگرام بلافاصله متوقف می‌گردد.
4. **سیاست حافظهٔ آپدیت:** Bot API آپدیت‌ها را حداکثر ۲۴ ساعت نگه می‌دارد؛ Offset در دیتابیس ذخیره می‌شود تا Restart باعث گم‌شدن یا تکرار نشود. تاریخچهٔ قدیمی‌تر از اولین اجرا پردازش نمی‌شود.

---

## ۵. وضعیت آداپتورهای پلتفرم‌ها

| پلتفرم | وضعیت پیش‌فرض | جزئیات فنی |
|---|---|---|
| **Mock** | فعال در `mock_mode` | شبیه‌ساز کامل تأخیر، آلبوم چندرسانه‌ای، `FloodWait`، خطای شبکه و مجوزها |
| **Telegram Bot API** | آماده بهره‌برداری | ارسال متن، عکس، ویدیو، فایل، آلبوم (`sendMediaGroup`)، بررسی مجوز `getChatMember` و پشتیبانی چندتوکنی |
| **Telegram Bot API Collector** | آماده | دریافت `channel_post`، فیلتر 📞، گروه‌بندی آلبوم و Forward با همان ربات؛ بدون Session شخصی |
| **Instagram** | `BLOCKED_BY_STORAGE_POLICY` | صرفاً Meta Graph API رسمی؛ به دلیل نیاز API رسمی به URL عمومی و سیاست Zero External Staging مسدود است؛ استوری کپشن‌دار هم به `needs_manager_review` می‌رود |
| **Bale** | `Disabled` (Feature-Toggled) | کلاینت رسمی Bot API پیاده‌سازی شده و تا تست زنده با حساب واقعی خاموش است |
| **Rubika** | `Disabled` (Feature-Toggled) | کلاینت رسمی Bot API v3 پیاده‌سازی شده و تا تست زنده با حساب واقعی خاموش است |

---

## ۶. تست خودکار، تست بار و تست آشوب (Chaos)

```powershell
python -m pytest -q
```

مجموعه تست شامل **۶۶۹ تست خودکار** است (شامل Collector جدید Bot API، فیلتر 📞، آلبوم، Dedupe، Restart، صف و مسیر Forward):
- رمزنگاری `AES-256-GCM` و ذخیره توکن چنداکانتی
- ماشین وضعیت تحویل، بازیابی پس از کرش و عدم تکرار خودکار `unknown_result`
- ایزوله‌سازی `FloodWait` فقط روی اکانت درگیر (بدون توقف سایر اکانت‌ها)
- تست بار (`test_load.py`)، شبیه‌ساز مقیاس ۳۰۰ مقصد، و تست آشوب (`test_chaos.py`)
- قوانین سخت‌گیرانه `JoinGovernor` (حداکثر ۱ عضویت در ۲۰ دقیقه، حفاظت مطلق از عضویت‌های ازپیش‌موجود، الزام تأیید صریح مدیر و مجوز API)
- خروجی اکسل ایمن (قالب متنی `@` برای شماره‌ها + فیلتر `DNT` + ضد Formula Injection)
- تشخیص شکاف منبع (`SourceGap`)، متریک‌های Prometheus و احراز هویت توکنی داشبورد وب

---

## ۷. ساختار پروژه

```text
MultiPlatformPublisher/
├── mpp/
│   ├── app.py                        # هسته هماهنگ‌کننده، شبیه‌ساز مقیاس و گزارش اجرایی
│   ├── cli.py                        # رابط خط فرمان (۴۷ زیرفرمان)
│   ├── dashboard.py                  # مرکز عملیات وب فارسی (RTL، محلی، توکن‌دار)
│   ├── config.py                     # بارگذاری تنظیمات TOML و متغیرهای محیطی
│   ├── database/                     # ۴۴ جدول SQLAlchemy + SQLite WAL + مهاجرت نسخه‌بندی‌شده (v21)
│   ├── core/                         # content_engine, routing_engine, queue_manager,
│   │                                 # delivery_manager, scheduler, state_manager,
│   │                                 # formatter, metrics, capacity
│   ├── platforms/                    # base_adapter, mock_adapter, telegram/bot_adapter,
│   │                                 # instagram, bale, rubika
│   ├── collectors/                   # source_collector (Bot API), telegram_updates, links, join_governor
│   ├── contacts/                     # مدیریت دستی مخاطبین، DNT و خروجی امن CSV/XLSX
│   ├── media/                        # storage (SHA-256 dedup), converter, temp
│   ├── security/                     # dpapi (ctypes), crypto (AES-256-GCM), store, single_instance
│   ├── network/                      # بررسی غیرمخرب مسیر VPN و Kill Switch
│   ├── admin/                        # telegram_bot (فارسی دکمه‌ای), local_manager (Tkinter)
│   └── backup/                       # بکاپ/بازگردانی رمزنگاری‌شده با GLOBAL_STOP پس از بازیابی
├── scripts/
│   ├── phase0_*.py                   # اسکریپت‌های ممیزی فاز صفر
│   └── windows/                      # اسکریپت‌های نصب و Windows Task Scheduler (بدون Docker/WSL)
├── tests/                            # ۶۶۹ تست واحد، یکپارچه، امنیتی، بار و آشوب
└── docs/                             # ARCHITECTURE.md, RUNBOOK.md, FINAL_PHASE_REPORT.md, phase-0/
```

## ۸. اپ دسکتاپ مستقل MPP Studio

`mpp/studio` یک رابط PySide6 راست‌به‌چپ با همان دادهٔ زندهٔ هسته است: داشبورد،
مشتریان، ربات‌ها، دستیار هوشمند، شبکه/تونل، رویدادها و تنظیمات. منطق کسب‌وکار
همان سرویس‌های `mpp.*` است و UI فقط snapshot می‌خواند.

```powershell
pip install -e ".[studio]"
python -m mpp studio
```

- اگر موتور MPP جای دیگری در حال اجرا باشد، Studio به‌صورت نمایشگر زنده باز می‌شود؛
  در غیر این صورت خودش قفل موتور را می‌گیرد و scheduler را اجرا می‌کند.
- بستن پنجره آن را به سینی سیستم می‌برد؛ خروج کامل از منوی tray انجام می‌شود.
- ساخت نسخهٔ ویندوز:

```powershell
python -m PyInstaller --noconfirm --clean packaging/studio.spec
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name MPP-Studio-Setup-1.0.0 --distpath dist --workpath build/studio-installer `
  --add-data "dist/MPP-Studio;payload" packaging/studio_installer.py
```
