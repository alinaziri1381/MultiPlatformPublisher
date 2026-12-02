# ممیزی محیط — فاز صفر

**هدف:** اثبات اینکه ماشین ویندوزی هدف، پیش‌نیازهای اجرای MultiPlatformPublisher را دارد، **پیش از** نوشتن حتی یک خط کد عملیاتی.

**اسکریپت:** `scripts/phase0_env_audit.py`  
**خروجی:** گزارش متنی + JSON

---

## ۱. نحوه اجرا روی ماشین هدف

```powershell
py -3 scripts\phase0_env_audit.py --json docs\phase-0\env_report_windows.json
```

گزینه‌ها:

| گزینه | کاربرد |
|---|---|
| `--json <path>` | نوشتن گزارش کامل ماشین‌خواندنی |
| `--check-egress` | بررسی IP خروجی (برای مقایسه حالت VPN وصل/قطع) |
| `--allow-non-windows` | فقط برای توسعه در Linux/CI؛ سیستم‌عامل غیر ویندوزی را به هشدار تبدیل می‌کند |

**کد خروجی:** `0` = بدون خطای سخت، `1` = حداقل یک خطای سخت.

---

## ۲. فهرست بررسی‌ها

| # | بررسی | شدت | چه چیزی را اثبات می‌کند |
|---|---|---|---|
| ۱ | `check_os` | بحرانی | ویندوز ۱۰ (build ≥ 10240) یا ۱۱ (build ≥ 22000) |
| ۲ | `check_python` | بحرانی | Python 3.11+ |
| ۳ | `check_admin_rights` | اطلاعاتی | دسترسی Administrator (فقط برای OpenVPN/Route) |
| ۴ | `check_disk_space` | بحرانی | حداقل ۵ GB فضای آزاد |
| ۵ | `check_sqlite_wal` | بحرانی | پشتیبانی WAL، Foreign Keys، `busy_timeout=10000` |
| ۶ | `check_dpapi` | بحرانی | Round-trip موفق `CryptProtectData` / `CryptUnprotectData` |
| ۷ | `check_mutex` | بحرانی | تک‌نسخه‌ای بودن: پروسه دوم `ERROR_ALREADY_EXISTS` می‌گیرد |
| ۸ | `check_vpn_adapters` | اطلاعاتی | وجود آداپتور TAP/Wintun (پیش‌نیاز جداسازی مسیری) |
| ۹ | `check_optional_modules` | اطلاعاتی | موجودیت کتابخانه‌های فاز ۱ |
| ۱۰ | `check_egress_ip` | هشدار | IP خروجی فعلی (برای مقایسه با VPN) |

---

## ۳. توضیح فنی هر بررسی

### ۳.۱ `check_os`

- ویندوز ۱۱ خود را به‌صورت `release=10` و `build ≥ 22000` معرفی می‌کند؛ بنابراین فقط `release` کافی نیست و build هم بررسی می‌شود.
- در Linux با `--allow-non-windows` این بررسی به هشدار تبدیل می‌شود تا توسعه اسکریپت ممکن باشد.

### ۳.۲ `check_sqlite_wal`

هر اتصال باید این PRAGMAها را داشته باشد:

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=10000;
```

اسکریپت این چهار مورد را روی یک دیتابیس موقت واقعی اعمال و مقدار برگشتی را می‌خواند. `journal_mode` باید `wal` باشد (نه `delete` یا `truncate`).

**نکته مهم:** `journal_mode=WAL` روی برخی فایل‌سیستم‌های شبکه‌ای (SMB/NFS) کار نمی‌کند. دیتابیس باید روی دیسک محلی باشد.

### ۳.۳ `check_dpapi`

- با `ctypes` و بدون وابستگی به `pywin32`، یک رشته فرضی را با `CryptProtectData` رمز و با `CryptUnprotectData` باز می‌کند.
- در صورت موفقیت، می‌توان کلید اصلی AES-256-GCM را با DPAPI محافظت کرد (پیش‌فرض: محدوده کاربر فعلی ویندوز).
- **محدودیت:** کلید محافظت‌شده با DPAPI فقط روی همان پروفایل ویندوزی و همان ماشین قابل بازیابی است. برای بکاپ، باید نسخه رمزنگاری‌شده با یک کلید مستقل (که جداگانه و ایمن نگهداری می‌شود) تولید شود.

### ۳.۴ `check_mutex`

- یک `Windows Named Mutex` با نام `Global\MultiPlatformPublisher_Phase0_Probe` ساخته می‌شود.
- یک پروسه فرزند همان Mutex را می‌سازد؛ اگر `GetLastError() == 183` (`ERROR_ALREADY_EXISTS`) بگیرد، یعنی تک‌نسخه‌ای بودن به‌درستی کار می‌کند.
- در برنامه اصلی، همان الگو با نام `Global\MultiPlatformPublisher` و نگهداری Handle تا پایان عمر پروسه استفاده می‌شود.

### ۳.۵ `check_vpn_adapters`

- با `Get-NetAdapter` فهرست آداپتورها را می‌خواند و آداپتورهای شامل `tap`, `wintun`, `openvpn`, `wireguard`, `vpn` را علامت می‌زند.
- **وجود آداپتور به‌تنهایی به معنی ایزوله بودن ترافیک نیست.** برای اثبات مسیر، از `scripts/phase0_vpn_probe.py` استفاده کنید.

### ۳.۶ `check_optional_modules`

| بسته | نقش در فاز ۱ |
|---|---|
| `telethon` | MTProto (دریافت منابع متعلق به کاربر) |
| `aiogram` | Bot API |
| `aiohttp_socks` / `python_socks` | اتصال از طریق SOCKS5 |
| `PIL` | تبدیل فنی تصویر |
| `sqlalchemy` / `alembic` | مدل‌ها و مهاجرت |
| `cryptography` | AES-256-GCM |
| `psutil` | پایش منابع |
| `openpyxl` | خروجی گزارش (در صورت نیاز) |

---

## ۴. معیار عبور فاز صفر

| شرط | مقدار مورد انتظار |
|---|---|
| `check_os` | PASS روی ماشین ویندوزی هدف |
| `check_python` | ≥ 3.11 |
| `check_disk_space` | ≥ 5 GB |
| `check_sqlite_wal` | `journal_mode=wal`, `foreign_keys=1`, `busy_timeout_ms=10000` |
| `check_dpapi` | PASS (round-trip) |
| `check_mutex` | PASS (پروسه دوم تشخیص داد) |
| `hard_failures` | `[]` |

---

## ۵. رفع خطاهای رایج

| خطا | علت محتمل | راه‌حل |
|---|---|---|
| `check_os: build=None` | اجرا روی غیر ویندوز | روی ماشین هدف اجرا شود |
| `check_sqlite_wal: journal_mode=delete` | دیتابیس روی شبکه یا PRAGMA قبل از اتصال اعمال نشده | دیتابیس روی دیسک محلی؛ PRAGMA در هر اتصال |
| `check_dpapi: Access denied` | پروفایل roamming یا سرویس تحت حساب سیستمی | اجرا با پروفایل کاربر عادی؛ در سرویس Windows، از `CryptProtectData` با `CRYPTPROTECT_LOCAL_MACHINE` فقط با تحلیل ریسک |
| `check_mutex: child_detected=False` | پروسه فرزند اجرا نشد (آنتی‌ویروس/سیاست) | بررسی لاگ فرزند؛ اجرای دستور `python -c` در همان محیط |
| `check_vpn_adapters: PowerShell not found` | PowerShell Core نصب نیست | نصب PowerShell یا اجرای دستی `Get-NetAdapter` |
