# Runbook عملیاتی — MultiPlatformPublisher v3.0

## ۱. چک‌لیست شروع روزانه (قبل از ساعت ۱۰:۰۰)

```powershell
cd MultiPlatformPublisher
.venv\Scripts\activate
python -m mpp doctor                  # بررسی WAL، کلید رمزنگاری، فضای خالی و آداپتورها
python -m mpp capacity --posts 15     # اطمینان از توازن مقصدها بین اکانت‌ها
python -m mpp status                  # بررسی صف، هشدارها و وضعیت GLOBAL_STOP
python -m mpp run                     # اجرای موتور زمان‌بند، نگهداری خودکار و ربات مدیر
```

برای پایش تصویری زنده در مرورگر محلی:
```powershell
python -m mpp dashboard --host 127.0.0.1 --port 8765
```

---

## ۲. گردش کار بررسی موارد (`needs_manager_review`)

```powershell
python -m mpp review --limit 50
```

| کد خطا | معنا و اقدام اصلاحی |
|---|---|
| `CAPTION_TOO_LONG` | متن یا کپشن رسانه بیش از سقف پلتفرم است؛ طبق قرارداد Formatter کوتاه‌سازی خودکار ممنوع است. متن منبع را اصلاح یا رد کنید. |
| `ALBUM_TOO_LARGE` | تعداد آیتم‌های آلبوم بیش از ۱۰ مورد است. |
| `PERMISSION_DENIED` | اکانت/ربات در کانال مقصد ادمین نیست یا حق ارسال ندارد. |
| `PERMISSION_UNKNOWN` | امکان احراز قطعی مجوز از فیلدهای API نبوده است (`unknown ≠ permitted`). |
| `STORY_CAPTION_NOT_SUPPORTED_NATIVELY` | استوری اینستاگرام فیلد کپشن بومی ندارد؛ سایر مقصدها بدون توقف ادامه یافته‌اند. |
| `BLOCKED_BY_STORAGE_POLICY` | اینستاگرام نیازمند سرور عمومی است و با سیاست Zero External Staging متوقف شده است. |

پس از رفع علت:
```powershell
python -m mpp approve <delivery_id>
# یا برای لغو دائمی:
python -m mpp reject <delivery_id>
```

---

## ۳. تعیین تکلیف ایمن نتایج نامشخص (`unknown_result`)

وقتی ارتباط شبکه دقیقاً پس از ارسال درخواست قطع شود یا پردازه حین ارسال ری‌استارت گردد، تحویل به `unknown_result` می‌رود و **هرگز به‌صورت خودکار ارسال مجدد نمی‌شود** تا پست تکراری در کانال منتشر نشود.

۱. ابتدا لیست را ببینید:
```powershell
python -m mpp unknown
```
۲. کانال مقصد را بررسی کنید و تصمیم قطعی را ثبت نمایید (در `AuditLog` ثبت می‌شود):
```powershell
# حالت الف: پیام در کانال مقصد منتشر شده است
python -m mpp resolve-unknown <id> --decision confirmed_sent --remote-id 1234

# حالت ب: پیام در کانال مقصد نرسیده است -> بازگشت امن به صف
python -m mpp resolve-unknown <id> --decision confirmed_not_sent

# حالت ج: انصراف و توقف دائمی
python -m mpp resolve-unknown <id> --decision stop
```
همین سه دکمه در **ربات تلگرام مدیر (`/unknown`)**، **مرکز عملیات وب** و **پنل اضطراری Tkinter (`gui`)** نیز در دسترس است.

---

## ۴. پایش شکاف منابع (`SourceGap`) و پیش‌نمایش بدون ارسال (`dry-run`)

- اگر بین آخرین شماره پیام ذخیره‌شده (`SourceCheckpoint`) و پیام جدید پرش عددی رخ دهد، یک رکورد `SourceGap` ثبت می‌شود:
  ```powershell
  python -m mpp gaps
  ```
- برای تست قواعد مسیریابی و Formatter روی یک پیام بدون هیچ تماس شبکه‌ای:
  ```powershell
  python -m mpp dry-run <message_id>
  ```

---

## ۵. بکاپ خودکار، بکاپ دستی و بازگردانی امن

- موتور در حین اجرا (`mpp run`) در صورت گذشتن بیش از ۲۴ ساعت از آخرین بکاپ، به‌طور خودکار بکاپ رمزنگاری‌شده (`AES-256-GCM`) می‌سازد و سیاست نگهداری (`keep_daily=7`, `keep_weekly=4`) را اعمال می‌کند.
- اسکریپت `scripts\windows\register_tasks.ps1` نیز یک تسک روزانه ساعت `09:30` در Windows Task Scheduler ثبت می‌کند.
- بازگردانی:
  ```powershell
  python -m mpp restore data\backups\mpp-....enc
  ```
  پس از بازگردانی، سامانه **تضمینی در حالت `GLOBAL_STOP=true`** بالا می‌آید و تمام تحویل‌های باز قدیمی به `needs_manager_review` منتقل می‌شوند تا هیچ پیام کهنه‌ای ناخواسته بازانتشار نشود. پس از بازبینی، با `/resume` در ربات مدیر یا دکمه «ادامه انتشار» در داشبورد، سیستم را فعال کنید.

---

## ۶. خروجی ایمن مخاطبین و گزارش مدیریتی

```powershell
# خروجی اکسل با فرمت متنی (@) برای شماره تلفن‌ها و حذف خودکار شماره‌های DNT
python -m mpp export-contacts contacts_safe.xlsx --format xlsx --exclude-dnt

# تولید گزارش اجرایی مستقل HTML فارسی
python -m mpp export-report daily_report.html
```

---

## ۷. سیاست ویرایش و حذف پیام در کانال مبدأ (صریح)

- سامانه فقط **پیام‌های جدید** را فوروارد می‌کند؛ عمداً هیچ هندلری برای `edited_message` یا حذف پیام وجود ندارد.
- اگر پیام مبدأ **ویرایش** شود: نسخهٔ فورواردشده در مقصدها تغییر نمی‌کند (فوروارد، کپی مستقل با برچسب منبع است). انتشار نسخهٔ جدید تصمیم مدیر و یک پست جدید است.
- اگر پیام مبدأ **حذف** شود: نسخهٔ فورواردشده در مقصدها باقی می‌ماند؛ تلگرام حذف منبع را به مقاصد منتقل نمی‌کند. پاک‌سازی دستی از مقصدها کار مدیر است.
- یگانگی بر پایهٔ `(source_id, source_message_id)` تضمین می‌کند همان پیام هرگز دو بار فوروارد نشود.
- پرچم `story_enabled` دیگر مسیری تولید نمی‌کند: Bot API تلگرام متد انتشار استوری ندارد و این مسیر عمداً حذف شد تا صف از `needs_manager_review` پر نشود.
- قفل ایمنی: پیش از هر ارسال، وضعیت VPN دوباره سنجیده می‌شود (بازهٔ پیش‌فرض ۱۵ ثانیه + بررسی فوری). اگر مسیر امن نباشد، تحویل بدون مصرف تلاش به صف برمی‌گردد.

---

## ۸. راه‌اندازی اولین اجرای واقعی (تأیید مدیر اجباری)

پیش‌فرض امن: تا وقتی مدیر تأیید نکند، هیچ فوروارد واقعی ارسال نمی‌شود؛ صف پر می‌شود ولی چیزی ارسال یا حذف نمی‌شود.

```powershell
# ۱) تنها ربات مدیر (همان ربات Collector و Publisher). توکن فقط در ترمینال.
# توکن را در خط فرمان نگذارید؛ دستور آن را به‌صورت مخفی می‌پرسد.
python -m mpp add-account --platform telegram --label manager-bot --kind bot
# سپس در config/settings.toml: bot_enabled = true، admin_bot_account_id = <id>،
# admin_ids = [<numeric_id>]. ربات را در کانال مبدأ و گروه‌های مقصد ادمین کنید.

# ۲) کانال مبدأ؛ ربات باید ادمین کانال باشد تا channel_post دریافت شود.
python -m mpp add-source --external-id @my_source --title "کانال منبع"
# اگر بررسی زنده موفق نشود، منبع با permission=unknown می‌ماند و Collector
# تا تأیید صریح مدیر آن را پردازش نمی‌کند:
python -m mpp approve-source <source_id>          # تأیید دسترسی
python -m mpp approve-source <source_id> --deny   # رد دسترسی

# ۳) گروه‌های مقصد؛ به‌طور پیش‌فرض به همان ربات مدیر وصل می‌شوند.
python -m mpp add-destination --external-id @my_group --kind group
# بررسی read-only پیش از تأیید:
python -m mpp check-access --source @my_source --destination @my_group

# ۴) پیش‌نمایش (بدون تماس با شبکه): چه چیزی، به کجا، فوروارد یا کپی و چرا
python -m mpp dry-run --pending --limit 10

# ۵) تأیید شروع واقعی (یا از پنل: /setup → دکمه «تأیید شروع فوروارد واقعی»)
python -m mpp arm

# ۶) اجرا
python -m mpp run
```

- در پنل ادمین: `/sources`، `/destinations`، `/accounts` برای دیدن توپولوژی؛ `/addsource @ch عنوان` و `/adddest @grp عنوان` (با ربات مدیر) برای افزودن؛ `/dryrun` پیش‌نمایش؛ `/setup` وضعیت آمادگی و دکمهٔ تأیید؛ `/disarm` لغو تأیید و توقف انتشار واقعی (صف حفظ می‌شود).
- `/addsource` ابتدا ادمین‌بودن ربات در کانال را با `getChatMember` بررسی می‌کند: نتیجهٔ `permitted` فقط با وضعیت administrator/creator ثبت می‌شود؛ در غیر این صورت `unknown`/`denied` می‌ماند و Collector آن را رد می‌کند تا `/approvesource <id>` (یا `mpp approve-source`). `/denysource <id>` هم موجود است. `/setup` منابع بدون تأیید را هشدار می‌دهد.
- هشدار `FIRST_RUN_NOT_ARMED` در `status` و داشبورد تا زمان تأیید دیده می‌شود.
- اگر `GLOBAL_STOP` فعال باشد، `arm` آن را نیز آزاد می‌کند؛ پیش از این کار `dry-run --pending` را بررسی کنید.

---

## ۹. کلید DPAPI، بکاپ قابل انتقال و Task Scheduler

### کلید و escrow

کلید مستر در `data/keys/master.key` با DPAPI به **همین کاربر ویندوز** گره خورده است. برای بازیابی روی ماشین/کاربر دیگر:

```powershell
# وضعیت (هیچ رازی چاپ نمی‌شود؛ فقط fingerprint)
python -m mpp key-status

# یک کپی رمزگذاری‌شده با passphrase (حداقل ۱۰ نویسه؛ فقط از ترمینال)
python -m mpp key-export D:\secure\mpp-master-key.escrow

# روی ماشین مقصد، پس از استقرار کد و قبل از restore دیتابیس:
python -m mpp key-import D:\secure\mpp-master-key.escrow --confirm
python -m mpp restore D:\secure\mpp-backup.enc
```

- `key-import` قبل از جایگزینی کلید، با ciphertextهای موجود تست می‌کند که کلید درست است؛ در صورت عدم تطابق چیزی را تغییر نمی‌دهد.
- کلید قبلی به‌صورت `master.key.pre-import-<timestamp>.bak` نگه داشته می‌شود.
- `mpp restore` قبل از جایگزینی، یک بکاپ ایمنی `pre-restore` می‌سازد و پس از بازیابی در `GLOBAL_STOP` بالا می‌آید.
- passphrase را در چت، فایل پروژه، لاگ یا history نگذارید.

### Task Scheduler

```powershell
# فقط اعتبارسنجی؛ هیچ تسکی ثبت نمی‌شود
powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1 -WhatIf

# ثبت واقعی (با همان کاربر ویندوزی که master.key را دارد)
powershell -ExecutionPolicy Bypass -File scripts\windows\register_tasks.ps1

# بازگشت
powershell -ExecutionPolicy Bypass -File scripts\windows\unregister_tasks.ps1
```

- هر دو تسک با principal همان کاربر، `Interactive` و `RunLevel Limited` ثبت می‌شوند؛ اجرا به‌صورت SYSTEM ممنوع است چون DPAPI در آن پروفایل قابل بازگشایی نیست.
- تسک موتور در `AtLogOn` و با `MultipleInstances IgnoreNew` اجرا می‌شود؛ تسک بکاپ روزانه ۰۹:۳۰.
- این نسخه هیچ `api_hash` یا Session شخصی ندارد؛ تنها راز موردنیاز توکن ربات است که در فروشگاه رمزنگاری‌شده یا `config/settings.toml` محلی (غیرقابل commit) نگه داشته می‌شود.
