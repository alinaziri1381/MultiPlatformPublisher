# مدیریت Secret — MultiPlatformPublisher

هدف: هیچ اعتبارنامهٔ واقعی در GitHub نباشد و Agentهای آینده بدانند هر متغیر **کجا**
تنظیم می‌شود، بدون اینکه مقدارش را در مستندات ببینند.

> **قاعده:** در این سند فقط **نام** متغیر و **محل** تنظیم ثبت می‌شود. مقدار هرگز.

---

## ۱. فهرست متغیرها (نام و محل، بدون مقدار)

| متغیر | کاربرد | محل تنظیم درست | در مخزن؟ |
|---|---|---|---|
| `MPP_BOT_TOKEN` | توکن ربات مدیر (Bot API) | `.env` یا داشبورد → انبار رمزنگاری‌شده | ❌ |
| `MPP_TELEGRAM_API_ID` | اکانت شخصی (MTProto) | `.env` / پنل تنظیمات | ❌ |
| `MPP_TELEGRAM_API_HASH` | اکانت شخصی (MTProto) | `.env` / پنل (AES-GCM) | ❌ |
| `MPP_MASTER_KEY` | کلید اصلی ۳۲ بایتی | متغیر محیطی یا DPAPI (`data/keys/master.key`) | ❌ |
| `MPP_DB_URL` | آدرس دیتابیس | `.env` (خالی = SQLite محلی) | ❌ |
| `MPP_TELEGRAM_PROXY` | شنوندهٔ تونل محلی | `.env` | ❌ |
| `MPP_PROXY_URL` | پروکسی خروجی | `.env` | ❌ |
| `MPP_GITHUB_TOKEN` | نمایش «GitHub من» (خواندنی) | `.env` یا داشبورد | ❌ |
| `MPP_INSTAGRAM_TOKEN` | آداپتور اینستاگرام | `.env` | ❌ |
| `MPP_INSTAGRAM_USER_ID` | آداپتور اینستاگرام | `.env` | ❌ |
| `MPP_BALE_TOKEN` | آداپتور بله | `.env` | ❌ |
| `MPP_RUBIKA_TOKEN` | آداپتور روبیکا | `.env` | ❌ |
| `OPENAI_API_KEY` / `MPP_AI_API_KEY` | دستیار پشتیبانی AI | `.env` یا داشبورد | ❌ |
| `OPENAI_BASE_URL` / `MPP_AI_BASE_URL` | آدرس سازگار OpenAI | `.env` | ⚠️ فقط مقدار عمومی |
| `MPP_AI_MODEL` | نام مدل | `.env` | ⚠️ مقدار عمومی |

فایل نمونه: [`.env.example`](../../.env.example) — همهٔ مقادیر خالی یا Placeholder.
مقادیر واقعی فقط در `.env` (git-ignored) یا انبار رمزنگاری‌شدهٔ `data/`.

---

## ۲. چهار لایهٔ نگهداری Secret در محصول

| لایه | چه چیزی | کجا | محافظت |
|---|---|---|---|
| ۱. متغیر محیطی | راه‌اندازی اولیه، CI محلی | شل / `.env` | خارج از Git |
| ۲. فایل `.env` | تنظیمات محلی مالک | ریشهٔ پروژه | `.gitignore` |
| ۳. انبار رمزنگاری‌شده | توکن ربات، `api_hash`، Session | جدول‌های دیتابیس | AES-256-GCM |
| ۴. کلید اصلی | ۳۲ بایت تصادفی | DPAPI ویندوز (`data/keys/master.key`) | مقید به پروفایل همان ماشین |

نکات پیاده‌سازی (منبع: `mpp/security/`, `mpp/platforms/credentials.py`):

- `api_hash` فقط به‌صورت ciphertext پایه۶۴ در `api_credentials.api_hash_secret_ref` ذخیره
  می‌شود؛ فهرست‌ها فقط ماسک (`••••••••`) و طول هش را برمی‌گردانند.
- هیچ صفحه، لاگ یا پاسخ API مقدار خام را برنمی‌گرداند.
- `MPP_MASTER_KEY` اگر تنظیم نشود، کلید DPAPI همان ماشین استفاده می‌شود. یعنی:
  **بکاپ روی ماشین دیگر بدون `mpp key-import` قابل باز کردن نیست** (محدودیت آگاهانه).

---

## ۳. قواعد فایل و `.gitignore`

- `.env`، `.env.*` و `*.env` نادیده گرفته می‌شوند؛ تنها استثنا `!.env.example`.
- `.env.example` فقط Placeholder دارد. مقادیر عمداً **خالی** هستند چون
  `mpp.config.load_env` مقدار خالی را «تنظیم‌نشده» می‌خواند و به منبع بعدی می‌رود؛
  یک Placeholder غیرخالی مثل `YOUR_BOT_TOKEN` به‌عنوان توکن واقعی (و نامعتبر) خوانده می‌شود.
- پوشه‌ها: `secrets/`, `credentials/`, `private/`, `private-config/`, `sessions/`,
  `runtime-data/`, `customer-data/`, `reports/`, `backups/`, `data/`, `logs/`.
- فایل‌ها: `*.session*`, `*.key`, `*.pem`, `*.pfx`, `*.p12`, `*.jks`, `*.keystore`,
  `*.ppk`, `*.ovpn`, `*.kdbx`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.pgpass`,
  `*.credentials`, `*_secret.*`, `*token*.json`.
- `.gitignore` روی فایل‌های **قبلاً tracked** اثر ندارد. اگر فایلی tracked بود، اول
  `git rm --cached <file>` (بدون حذف از دیسک)، سپس Commit.

> نکتهٔ مهم: کلمه‌هایی مثل `credentials` و `session` در **نام ماژول‌های کد** هم هستند
> (`mpp/platforms/credentials.py`, `mpp/platforms/session_manager.py`). این‌ها سورس‌اند و
> tracked می‌مانند. به همین دلیل `.gitignore` از الگوهای باریک و مسیرمحور استفاده می‌کند،
> نه glob کور مثل `*secret*`.

---

## ۴. چرخش (Rotation) اعتبارنامه

| Secret | گام‌ها |
|---|---|
| توکن ربات | ۱) `@BotFather` → `/revoke` ۲) توکن تازه در `.env` یا داشبورد ۳) `python -m mpp status` برای تأیید ۴) توکن کهنه را دور بینداز |
| `api_hash` | ۱) `my.telegram.org` → حذف کلید کهنه/ساخت تازه ۲) ثبت جفت تازه در پنل ۳) `mpp auth` برای Session تازه ۴) Session کهنه `Terminate` |
| Session اکانت | ۱) تلگرام → Devices → Terminate ۲) `mpp auth` ۳) حذف فایل `*.session` قدیمی از `data/` |
| کلید اصلی | ۱) بکاپ رمزنگاری‌شدهٔ تازه ۲) `mpp key-import` روی ماشین هدف ۳) رمزگذاری مجدد داده‌ها ۴) کلید قدیمی را نابود کن |
| کلید سرویس بیرونی | در پنل همان سرویس Revoke و مقدار تازه در `.env` |

پس از هر چرخش: `CURRENT_STATE.md` را به‌روز کن (فقط «چرخش انجام شد»، بدون مقدار) و
`CHANGELOG.md` را با نوع `security` ثبت کن.

---

## ۵. اسکن پیش از انتشار

```bash
# ۱) درخت کاری: فایل‌های tracked + untracked (احترام به .gitignore)
python scripts/security/scan_secrets.py --worktree

# ۲) فقط چیزی که Stage شده — همان چیزی که commit می‌شود
python scripts/security/scan_secrets.py --staged

# ۳) کل تاریخچهٔ Git (کندتر؛ قبل از انتشار عمومی اجرا کن)
python scripts/security/scan_secrets.py --history
```

خروجی فقط `file:line: rule` است؛ **مقدار چاپ نمی‌شود**. کد خروج `1` یعنی «توقف».

اگر Gitleaks نصب باشد، Hook آن را ترجیح می‌دهد:

```bash
gitleaks protect --staged --redact --config .gitleaks.toml
gitleaks detect --source . --redact --config .gitleaks.toml   # کل تاریخچه
```

فعال‌سازی Hook:

```bash
git config core.hooksPath .githooks
chmod +x .githooks/pre-commit scripts/security/scan_secrets.py
```

---

## ۶. پاسخ به حادثه (Secret لو رفته)

۱. **توقف انتشار.** هیچ commit/push تازه‌ای تا پاک‌سازی نکن.
۲. اعتبارنامه را افشاشده فرض کن و **فوراً** چرخش بده (بند ۴).
۳. فایل امن جایگزین بساز (نمونه/Placeholder) بدون تغییر دادهٔ اصلی کاربر.
۴. اگر در تاریخچه رفته، بازنویسی فقط با **مجوز صریح مالک** و هماهنگی کلون‌ها.
   `git push --force` بدون مجوز ممنوع است (AGENTS.md بند ۵).
۵. در `KNOWN_ISSUES.md` ثبت کن: تاریخ، نوع Secret، محل، اقدام انجام‌شده.
   **مقدار را ننویس.**
۶. اگر Secret دادهٔ مشتری هم لو رفته، مالک باید مشتری را مطلع کند.

---

## ۷. کارهای باقی‌مانده در این حوزه

- فعال‌سازی GitHub Secret Scanning و Push Protection در تنظیمات مخزن (کار مالک، از پنل GitHub).
- اجرای Gitleaks در CI به‌جای اسکنر داخلی، در صورت تمایل به قواعد غنی‌تر.
- ثبت چرخش دوره‌ای (پیشنهاد: هر ۹۰ روز) در تقویم مالک.
