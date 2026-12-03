# 📞 MultiPlatformPublisher

<div align="center">

### یک ربات، همهٔ گروه‌ها

**پیام‌های دارای ایموجی 📞 را از کانال مبدأ بگیر و خودکار به همهٔ گروه‌های مقصد فوروارد کن.**

<br/>

[![نسخه](https://img.shields.io/badge/version-3.0.0-6c5ce7?style=for-the-badge)](https://github.com/alinaziri1381/MultiPlatformPublisher/releases)
[![ویندوز](https://img.shields.io/badge/Windows-10%20%7C%2011-0078d6?style=for-the-badge&logo=windows&logoColor=white)](#)
[![پایتون](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=for-the-badge&logo=python&logoColor=white)](#)
[![تست](https://img.shields.io/badge/tests-669%20passing-00b894?style=for-the-badge)](#)
[![مجوز](https://img.shields.io/badge/license-MIT-fdcb6e?style=for-the-badge)](LICENSE)

<br/>

**[🌐 صفحهٔ معرفی](https://alinaziri1381.github.io/MultiPlatformPublisher/)** ·
**[🎛️ راهنمای گرافیکی](docs/USER_GUIDE_FA.md)** ·
**[🧠 مرجع تخصصی](docs/ADVANCED_FA.md)**

</div>

---

## 🚀 سه قدم تا اولین فوروارد

فقط سه خط؛ هیچ Docker، WSL یا سرور جداگانه‌ای لازم نیست.

```powershell
# ۱) نصب (یک‌کلیکی)
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1

# ۲) آماده‌سازی (تنظیمات، دیتابیس، کلید امنیتی)
python -m mpp init

# ۳) آزمون کامل بدون ارسال واقعی
python -m mpp demo --count 3 --image
```

> هنوز ربات را وصل نکرده‌ای؟ فرقی نمی‌کند — `demo` همهٔ چرخه را شبیه‌سازی می‌کند و چیزی به تلگرام نمی‌فرستد.
> برای اتصال واقعی: **[مرجع تخصصی → اتصال ربات](docs/ADVANCED_FA.md)**.

---

## 🧭 از کجا شروع کنم؟

| اگر می‌خواهی… | اینجا را ببین |
|---|---|
| 🎛️ با **پنجرهٔ گرافیکی** کار کنی و همه‌چیز را با دکمه ببینی | **[راهنمای گرافیکی](docs/USER_GUIDE_FA.md)** |
| 🧠 همهٔ **دستورهای CLI، امنیت، تست و معماری** را بدانی | **[مرجع تخصصی](docs/ADVANCED_FA.md)** |
| 🌐 نسخهٔ **سایت معرفی** را ببینی | **[صفحهٔ زنده](https://alinaziri1381.github.io/MultiPlatformPublisher/)** |
| 🏗️ **معماری و تصمیم‌های مهندسی** را بخوانی | **[ARCHITECTURE](docs/ARCHITECTURE.md)** |
| 🛠️ در **عملیات روزمره** مشکلی را رفع کنی | **[RUNBOOK](docs/RUNBOOK.md)** |

**تازه‌کار هستی؟** مسیر پیشنهادی: `install` → `init` → `demo` → `gui` → بعد ربات را وصل کن.

---

## ⚡️ در ۳۰ ثانیه چه‌کار می‌کند؟

```mermaid
flowchart LR
    A["📣 کانال مبدأ<br/>پیام‌های 📞"] --> B["🤖 ربات مدیر<br/>@alinaziribot"]
    B --> C[("🗄️ صف محلی<br/>SQLite")]
    C --> D["👥 گروه ۱"]
    C --> E["👥 گروه ۲"]
    C --> F["👥 گروه …"]
```

- ربات در کانال مبدأ **ادمین** است و `channel_post`ها را می‌گیرد.
- اگر پیام 📞 باشد، در صف محلی قرار می‌گیرد و به گروه‌های مقصد فوروارد می‌شود.
- همهٔ رسانه‌ها با اثرانگشت `SHA-256` روی **همین کامپیوتر** نگه‌داری می‌شوند؛ هیچ فایل یا لینکی به بیرون نمی‌رود.

---

## ✨ چهار قولی که به آن پایبندیم

| | قول | یعنی چه |
|---|---|---|
| 🔒 | **همه‌چیز محلی** | دیتابیس، رسانه‌ها و کلید رمزنگاری روی همین سیستم می‌مانند. |
| 🧾 | **فوروارد اصل، بدون بازنویسی** | متن، کپشن، فرمت، عکس و آلبوم همان‌طور که هست منتقل می‌شوند. |
| 🧩 | **نگاشت ثابت** | هر گروه دقیقاً به یک حساب ارسال وصل است؛ خطای `FloodWait` فقط همان حساب را متوقف می‌کند. |
| 🛑 | **هیچ ارسال تکراری** | نتیجهٔ نامشخص هرگز خودکار تکرار نمی‌شود؛ تصمیم با مدیر است. |

---

## 🎛️ یک نگاه به پنجرهٔ گرافیکی

```powershell
python -m mpp gui
```

منوی راست، محتوا در چپ، اعداد فارسی و به‌روزرسانی زندهٔ هر ۵ ثانیه:

`داشبورد` · `گروه‌ها` · `مشتریان` · `خطاها` · `کنترل اضطراری` · `بررسی مدیر` · `دفتر ممیزی` · `امنیت`

همهٔ دکمه‌ها روی موتور واقعی اثر می‌گذارند و در دفتر ممیزی ثبت می‌شوند — نه فقط پنهان‌کردن دکمه.

---

## 🛟 سه پرسش پرتکرار

<details>
<summary><b>چرا هیچ‌چیز ارسال نمی‌شود؟</b></summary>

سه دلیل رایج: حالت `mock_mode` روشن است، ربات مدیر در گروه مقصد ادمین نیست، یا هنوز اولین اجرای واقعی را تأیید نکرده‌ای. وضعیت دقیق در `python -m mpp status` و در داشبورد دیده می‌شود.
</details>

<details>
<summary><b>آیا امن است؟</b></summary>

بله. توکن ربات با `DPAPI` ویندوز محافظت می‌شود، بکاپ‌ها با `AES-256-GCM` رمز می‌شوند و هیچ توکن یا Sessionی در صفحه‌ها، لاگ‌ها یا خروجی‌ها چاپ نمی‌شود.
</details>

<details>
<summary><b>روی سیستم دیگر هم کار می‌کند؟</b></summary>

بله. نصب روی ویندوز ۱۰/۱۱ بومی است (بدون WSL و Docker). بازگردانی روی سیستم تازه با `key-import` و `restore` انجام می‌شود؛ جزئیات در مرجع تخصصی.
</details>

---

<div align="center">

**[🎛️ شروع با پنجرهٔ گرافیکی](docs/USER_GUIDE_FA.md)** ·
**[🧠 مرجع کامل تخصصی](docs/ADVANCED_FA.md)** ·
**[📦 انتشارها](https://github.com/alinaziri1381/MultiPlatformPublisher/releases)**

<sub>MIT © علی نظیری · ساخته‌شده برای ویندوز ۱۰/۱۱ · <a href="LICENSE">مجوز</a></sub>

</div>

---

<div align="center">
<sub>ساخته شده با عشق برای جامعه فارسی زبانان ♥</sub>
</div>

---

## 🔍 کلیدواژه‌ها (Search / SEO)

ربات تبلیغات، ربات تبلیغاتی تلگرام، فورواردر تلگرام، فوروارد خودکار تلگرام، ربات فورواردر، پخش آگهی تلگرام، ارسال خودکار پیام تلگرام، علی نظیری، Ali Naziri، MultiPlatformPublisher، MPP، بدون Telethon، Bot API، فوروارد به گروه، ربات تلگرام، telegram ad bot, telegram forwarder, auto forwarder, MultiPlatformPublisher.

