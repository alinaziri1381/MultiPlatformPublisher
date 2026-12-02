# معماری — MultiPlatformPublisher

## ۱. نمای لایه‌ها

```text
┌──────────────────────────────────────────────────────────────┐
│ Admin: Telegram Bot (اختیاری) + CLI + Tkinter (اختیاری)       │
├──────────────────────────────────────────────────────────────┤
│ App (mpp/app.py) — wiring, Demo, Run, Restore                 │
├───────────────┬───────────────┬──────────────┬───────────────┤
│ ContentEngine │ RoutingEngine │ QueueManager │ Scheduler     │
│ (ingest/dedupe)│ (source→dest) │ (TTL, claim) │ (per-account)│
├───────────────┴───────────────┴──────────────┴───────────────┤
│ DeliveryManager (state machine, formatter, attempts)          │
├──────────────────────────────────────────────────────────────┤
│ Adapters: Mock | Telegram Bot (collector+publisher) | ...    │
├──────────────────────────────────────────────────────────────┤
│ MediaStorage (SHA-256) | Security (DPAPI/AES) | Network       │
├──────────────────────────────────────────────────────────────┤
│ SQLite WAL (23 tables) | Backup (encrypted) | Logs (redacted) │
└──────────────────────────────────────────────────────────────┘
```

---

## ۲. جریان داده

```text
کانال مبدأ (ربات ادمین)
   │  getUpdates/channel_post → telegram_updates (durable)
   │  فیلتر 📞 در text/caption + گروه‌بندی media_group_id
   ▼  IncomingMessage (بدون دانلود/بازسازی رسانه)

ContentEngine.ingest()
   ├── یکتا روی (source_id, source_message_id)
   ├── SHA-256 هر رسانه → MediaAsset (dedupe)
   └── پیش‌بردن SourceCheckpoint
   ▼
RoutingEngine.routes_for()
   ├── Destinationهای فعال
   ├── accepted_source_ids (خالی = همه)
   └── channel_post (+ story اگر story_enabled)
   ▼
QueueManager.enqueue()
   ├── PublicationJob (queued, expires_at = TTL)
   └── Delivery (pending) برای هر Route
   ▼
Scheduler (per-account serial, cross-account parallel)
   ├── پنجره 10:00–22:00
   ├── kill switch
   └── claim_next(account_id) → DeliveryManager.process()
   ▼
DeliveryManager
   ├── adapter preflight
   ├── permission == permitted
   ├── Formatter (بدون تغییر معنا)
   ├── COMMIT وضعیت publishing
   ├── adapter.send()  ← هیچ تراکنش DB باز نیست
   └── ثبت Attempt + وضعیت نهایی
```

---

## ۳. ماشین وضعیت تحویل

| از | به‌های مجاز |
|---|---|
| `pending` | `publishing`, `stopped` |
| `publishing` | `published`, `failed`, `needs_manager_review`, `stopped`, `unknown_result`, `pending` (retry) |
| `published` | — (پایانی) |
| `failed` | `pending` |
| `needs_manager_review` | `pending`, `stopped`, `published` |
| `stopped` | `pending` |
| `unknown_result` | — (پایانی؛ فقط تصمیم مدیر) |

**قاعده‌ی طلایی:** هیچ تراکنشی در حین شبکه باز نمی‌ماند. ابتدا `publishing` + `COMMIT`، سپس شبکه، سپس تراکنش کوتاه نتیجه.

---

## ۴. زمان‌بند

- **Per-Account Serial:** هر حساب یک صف مستقل دارد؛ در هر Tick حداکثر یک تحویل از هر حساب برداشته می‌شود.
- **Cross-Account Parallel:** حساب‌های مختلف در یک Tick موازی پردازش می‌شوند (`asyncio.gather`).
- **Pacing:** بعد از هر Tick موفق `batch_gap_seconds` (پیش‌فرض ۱۵ ثانیه) و هر `batch_size` Tick یک `inter_batch_gap_seconds` (پیش‌فرض ۶۰ ثانیه).
- **Window:** به‌طور پیش‌فرض ۲۴/۷ (`window_enabled=false`). در صورت فعال‌سازی، `window_start` تا `window_end` به وقت محلی اعمال می‌شود.
- **Kill Switch:** پیش از هر Tick بررسی می‌شود؛ در صورت شکست، همه‌ی آداپتورها `Paused` می‌مانند.

---

## ۵. پایگاه داده

- SQLite با `journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=10000` روی هر اتصال.
- ۲۳ جدول؛ یکتاگران مهم:
  - `(source_id, source_message_id)` روی `messages`
  - `sha256` روی `media_assets`
  - `(job_id, destination_id, operation_type)` روی `deliveries`
  - `normalized_url` روی `links`
  - `normalized_phone` روی `contacts`
- Migration: `schema_migrations` + `Base.metadata.create_all` (نسخه ۴؛ جدول `telegram_updates`).

---

## ۶. امنیت

| لایه | پیاده‌سازی |
|---|---|
| کلید اصلی | ۳۲ بایت تصادفی؛ روی ویندوز با DPAPI محافظت می‌شود |
| رمزنگاری داده | AES-256-GCM با nonce تصادفی ۹۶ بیت |
| Session/Token | فقط به‌صورت رمزنگاری‌شده ذخیره می‌شوند |
| تک‌نسخه‌ای | `Global\MultiPlatformPublisher` Mutex روی ویندوز، `flock` روی POSIX |
| لاگ | Rotating + Redaction توکن/شماره/رشته‌های حساس |
| بکاپ | `sqlite3.Connection.backup()` + رمزنگاری AES-GCM + `integrity_check` |

**محدودیت DPAPI:** کلید فقط روی همان پروفایل و همان ماشین قابل بازیابی است؛ بکاپ باید با کلید مستقلی نگهداری شود.

---

## ۷. معنای خطاها

| وضعیت | معنا | تکرار خودکار |
|---|---|---|
| `published` | موفق | — |
| `failed` | خطای قطعی یا پایان تلاش‌ها | فقط با تأیید مدیر |
| `needs_manager_review` | نقض Formatter، مجوز `denied/unknown`، آداپتور مسدود | با تأیید مدیر |
| `stopped` | توقف/انقضا/رد | با تأیید مدیر |
| `unknown_result` | درخواست روی سیم رفت، پاسخ نامشخص | **هرگز** |

---

## ۸. ماتریس آداپتورها

| پلتفرم | Preflight | Permission | Media | Story |
|---|---|---|---|---|
| Mock | ok | permitted/denied/unknown شبیه‌سازی | فایل محلی | supported |
| Telegram Bot | توکن لازم | `getChatMember` + `getChat` | `forwardMessage`/`forwardMessages` | پشتیبانی نمی‌شود |
| Instagram | `BLOCKED_BY_STORAGE_POLICY` | unknown | — | بدون caption |
| Bale | Feature Toggle | unknown | فقط متن | ندارد |
| Rubika | Feature Toggle | unknown | فقط متن | ندارد |
