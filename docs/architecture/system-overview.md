# نمای کلی سیستم

این صفحه **فهرست** معماری است، نه تکرار آن. مرجع تفصیلی لایه‌ها، ماشین وضعیت تحویل و
جریان داده در دو سند موجود است:

- [`ARCHITECTURE.md`](../../ARCHITECTURE.md) (ریشه) — نقشهٔ لایه‌ها و جریان یک پست،
  با تمرکز بر مرز موتور فورواردر و مرکز برند (هاب).
- [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md) — مرجع تفصیلی: لایه‌ها، جریان داده،
  ماشین وضعیت `Delivery`، زمان‌بند، پایگاه داده، امنیت، معنای خطاها، ماتریس آداپتورها.

> K-032: این دو سند هم‌پوشانی دارند و باید در T-040 ادغام شوند. تا آن زمان
> `docs/ARCHITECTURE.md` مرجع تفصیلی است.

## سندهای این پوشه

| سند | موضوع | وضعیت پیاده‌سازی موضوع |
|---|---|---|
| [`hybrid-always-on.md`](hybrid-always-on.md) | تصمیم کلی دو ناحیه‌ای Cloud + Windows | `PLANNED` |
| [`cloudflare-infrastructure.md`](cloudflare-infrastructure.md) | توپولوژی پیشنهادی لایهٔ Cloud | `PLANNED` |
| [`windows-execution-engine.md`](windows-execution-engine.md) | موتور محلی: امروز و فردا | `IMPLEMENTED` (محلی) / `PLANNED` (Always-On) |
| [`queue-and-recovery.md`](queue-and-recovery.md) | صف، claim، idempotency، بازیابی | `TESTED` (محلی) / `PLANNED` (مشترک) |
| [`security-architecture.md`](security-architecture.md) | لایه‌های امنیت و مرز Secret | `IMPLEMENTED` |

## خلاصهٔ ۶ خطی

1. **ورودی:** ربات ادمین `channel_post` کانال مبدأ را می‌گیرد و در `telegram_updates` ثبت می‌کند.
2. **موتور محتوا:** یکتایی پیام و dedupe رسانه با SHA-256 (`mpp/core/content_engine.py`).
3. **مسیرگذاری:** مقصدهای مجاز انتخاب می‌شوند (`routing_engine.py`, `routes/`).
4. **صف:** `PublicationJob` + یک `Delivery` برای هر مقصد (`queue_manager.py`).
5. **زمان‌بند:** هر حساب سریالی، حساب‌ها موازی، با pacing و Kill Switch (`scheduler.py`).
6. **تحویل:** ماشین وضعیت + آداپتور پلتفرم + ثبت تلاش (`delivery_manager.py`, `platforms/`).

## دو مرزی که نباید جابه‌جا شوند

- **مرز دادهٔ حساس:** Session، `api_hash`، کلید اصلی و دادهٔ مشتری فقط روی ماشین مالک.
  لایهٔ Cloud هرگز این‌ها را نمی‌بیند (ADR-004, ADR-006).
- **مرز موتور فورواردر و هاب:** هیچ صفحهٔ هاب صف، مقصد، اعتبار یا ارسال را صدا نمی‌زند؛
  هیچ کد فورواردری منوی برند را رندر نمی‌کند (ARCHITECTURE.md ریشه).
