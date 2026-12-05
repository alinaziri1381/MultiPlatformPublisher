# صف و بازیابی

## وضعیت

| بخش | وضعیت |
|---|---|
| صف محلی SQLite + claim + TTL | `TESTED` |
| ماشین وضعیت `Delivery` و `unknown_result` | `TESTED` |
| صف مشترک Cloud↔Windows | `PLANNED` (ADR-004) |

مرجع تفصیلی ماشین وضعیت: [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md) بندهای ۳ و ۴.

---

## ۱. صف امروز (محلی)

```text
Collector ─▶ ContentEngine.ingest ─▶ RoutingEngine ─▶ QueueManager.enqueue
                                                       ├── PublicationJob (queued, TTL)
                                                       └── Delivery (pending) × مقصد
Scheduler.tick ─▶ claim_next(account_id) ─▶ DeliveryManager.process ─▶ Adapter.send
```

قواعد کلیدی:

- **TTL:** کار منقضی‌شده به `stopped` می‌رود، نه ارسال دیرهنگام.
- **Claim:** هر حساب در هر Tick حداکثر یک تحویل برمی‌دارد؛ حساب‌ها موازی‌اند.
- **بدون تراکنش در شبکه:** ابتدا `publishing` + COMMIT، سپس شبکه، سپس تراکنش کوتاه (ADR-003).
- **یکتایی تحویل:** `(job_id, destination_id, operation_type)`.
- **Kill Switch:** پیش از هر Tick؛ در صورت فعال‌بودن هیچ آداپتوری ارسال نمی‌کند.

## ۲. ماشین وضعیت و بازیابی

| وضعیت | پایانی؟ | تکرار خودکار | بازیابی |
|---|---|---|---|
| `pending` | خیر | — | در صف می‌ماند |
| `publishing` | خیر | خیر | **بحرانی**: اگر برنامه crash کند، این وضعیت رهاشده می‌ماند |
| `published` | ✅ | — | تمام |
| `failed` | خیر (با تأیید) | خیر | بازگشت به `pending` با تصمیم مدیر |
| `needs_manager_review` | خیر | خیر | تصمیم مدیر |
| `stopped` | خیر | خیر | با تأیید |

### قاعدهٔ طلایی بازیابی

`publishing` رهاشده یعنی «ممکن است ارسال شده باشد». پس:

- ❌ هرگز خودکار به `pending` برنگردان (خطر ارسال دوباره).
- ✅ به `unknown_result` ببر و به مدیر نشان بده.
- ✅ مدیر با شاهد (پیام در مقصد؟) تعیین تکلیف می‌کند — Runbook بند ۳.

`unknown_result` پایانی است و **هرگز** خودکار تکرار نمی‌شود (ADR-007).

## ۳. صف مشترک (طرح)

| نیاز | راه‌حل پیشنهادی |
|---|---|
| تحویل at-least-once | Queues با retry و DLQ |
| جلوگیری از اجرای دوباره | `job_id` یکتا + ثبت اثر در دیتابیس محلی |
| جلوگیری از دو موتور هم‌زمان | `lease_until` (Queues + جدول lease، یا Durable Object) |
| قطعی موتور | lease منقضی → کار به موتور زندهٔ بعدی |
| کار سمی (poison) | سقف attempt → `failed` + هشدار، بدون loop |

### پیش‌نویس idempotency

```text
قبل از ارسال:   INSERT INTO processed_jobs(job_id)  -- یکتایی
اگر تکراری بود: نتیجهٔ قبلی را برگردان، ارسال نکن
بعد از ارسال:   وضعیت را ثبت کن (published / unknown_result)
```

این جدول باید **محلی** بماند؛ در Cloud فقط شناسهٔ کار و وضعیت است.

## ۴. تست‌هایی که برای پذیرش لازم است

- [ ] دو موتور، یک `job_id` → یک ارسال.
- [ ] crash در `publishing` → `unknown_result`، بدون تکرار.
- [ ] قطع موتور وسط کار → lease منقضی → موتور بعدی کار را برمی‌دارد (بدون ارسال دوباره).
- [ ] کار منقضی (TTL) → `stopped`.
- [ ] صف خالی → هیچ خطایی، هیچ چرخهٔ بی‌پایان.

تا وقتی این تست‌ها نوشته نشوند، صف مشترک `PLANNED` می‌ماند.
