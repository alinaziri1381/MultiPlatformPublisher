# موتور اجرای ویندوز (Windows Execution Engine)

این سند دو بخش دارد و مرزشان مهم است:

- **بخش الف — امروز (`IMPLEMENTED`):** چیزی که واقعاً در کد هست.
- **بخش ب — فردا (`PLANNED`):** اجزای Always-On که هنوز کد ندارند.

---

## الف. آنچه امروز وجود دارد

### ورود و wiring

`mpp/app.py` لایه‌ها را به هم وصل می‌کند و دستورهای `init`, `demo`, `run`, `restore` را
پوشش می‌دهد. `mpp/cli.py` رابط فرمان است و `python -m mpp` نقطهٔ ورود.

### اجزای فعال

| جزء | فایل | کار |
|---|---|---|
| جمع‌آور | `mpp/collectors/` | `channel_post` → `telegram_updates` |
| موتور محتوا | `mpp/core/content_engine.py` | یکتایی و dedupe SHA-256 |
| مسیرگذاری | `mpp/core/routing_engine.py` | انتخاب مقصد مجاز |
| صف | `mpp/core/queue_manager.py` | `PublicationJob` + `Delivery` با TTL و claim |
| زمان‌بند | `mpp/core/scheduler.py` | هر حساب سریالی، حساب‌ها موازی، pacing |
| تحویل | `mpp/core/delivery_manager.py` | ماشین وضعیت + آداپتور + Attempt |
| آداپتورها | `mpp/platforms/` | Telegram Bot، Mock، Instagram، Bale، Rubika |
| تونل | `mpp/tunnel/` | هستهٔ محلی، پروفایل، اتصال SOCKS/HTTP |
| Session شخصی | `mpp/platforms/telegram_session.py` | Telethon + رمزنگاری |
| بکاپ | `mpp/backup/` | AES-GCM + `integrity_check` |

### اجرای خودکار امروز

روی ویندوز، وظیفهٔ زمان‌بندی برای اجرای موتور در لاگین و بکاپ روزانه (۰۹:۳۰) در
`docs/ADVANCED_FA.md` بند ۲ آمده است. این «اجرا در لاگین» است، نه **Engine Supervisor**
با heartbeat و lease.

### محدودیت امروز

اگر برنامه بسته شود، هیچ فرایندی نیست که آن را برگرداند؛ هیچ heartbeatی نیست که سلامت
را گزارش کند؛ هیچ leaseای نیست که دو اجرای هم‌زمان را از هم جدا کند. این‌ها بخش ب است.

---

## ب. اجزای Always-On (طرح، `PLANNED`)

```text
Windows Service/Task (autostart)
        │
        ▼
Engine Supervisor ── heartbeat (۶۰s) ──▶ Cloud
        │
        ├── Lease Worker   : claim کارهای صف با lease_until
        ├── MTProto Runner : Session محلی، ارسال واقعی
        ├── Local Queue    : همان queue_manager امروز
        └── Recovery       : بازیابی کارهای نیمه‌کاره پس از بوت
```

| جزء | کار | معیار پذیرش |
|---|---|---|
| Autostart | اجرای خودکار پس از بوت/لاگین | تست: ری‌استارت ماشین → موتور بالا |
| Heartbeat | گزارش زنده‌بودن هر ۶۰ ثانیه | قطع موتور → `stale` در < ۳ دقیقه |
| Lease Worker | برداشتن کار با قفل زمانی | دو موتور، یک کار → یک اجرا |
| Recovery | تشخیص `publishing` رهاشده پس از crash | کار رهاشده → `unknown_result` یا بازگشت کنترل‌شده |
| Shutdown | خروج تمیز و آزادکردن lease | هیچ lease معلقی نماند |

### قواعد ثابت

- Session و `api_hash` فقط محلی می‌مانند (ADR-002, ADR-004).
- هیچ ارسال تکراری خودکار؛ `unknown_result` پایانی است (ADR-007).
- موتور هرگز به Cloud نمی‌گوید «چه چیزی» بفرستد بدون idempotency key.
- Kill Switch پیش از هر Tick بررسی می‌شود (رفتار امروز، باید حفظ شود).

---

## ج. دستورهای مرتبط امروز

```bash
python -m mpp init            # تنظیمات، دیتابیس، کلید امنیتی
python -m mpp demo            # چرخهٔ کامل بدون ارسال واقعی
python -m mpp run             # موتور واقعی
python -m mpp status          # وضعیت
python -m mpp gui             # پنجرهٔ گرافیکی
python -m mpp tunnel install-core
```

مرجع کامل CLI: [`docs/ADVANCED_FA.md`](../ADVANCED_FA.md) بند ۶.
