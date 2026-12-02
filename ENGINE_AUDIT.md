# ENGINE_AUDIT — Telegram Forwarder core engine

Date: 2026-11-28 · Scope: `mpp/` (local Windows app, Bot API only) · Mode: mock
mode left on, live sending disabled.

This audit was produced by reading the code and running the suite, not by
trusting earlier reports. Every claim below was checked against the files named
in it.

## 1. Verified architecture

```
Bot API getUpdates (single poller)
        │  durable inbox: telegram_updates (unique update_id)
        ▼
TelegramBotCollector  ── album grouping by media_group_id (debounce) + 📞 filter
        ▼
ContentEngine.ingest  ── unique (source_id, source_message_id), SHA-256 media dedup
        ▼
RoutingEngine         ── enabled destinations, blocked-title filter, rotate limit
        ▼
QueueManager.enqueue  ── publication_jobs + one delivery row per destination
        ▼
Scheduler (serial)    ── claim one delivery, one send in flight system-wide
        ▼
DeliveryManager       ── preflight → permission → forward/send → classify result
        ▼
deliveries + delivery_attempts (permanent history), metrics, audit_logs
```

Persistence: SQLite in WAL mode, foreign keys ON, busy timeout 10 s, versioned
migrations (`schema_migrations`) instead of Alembic.

## 2. What already worked (verified)

| Requirement | Status before | Evidence |
|---|---|---|
| Bot API collection, no MTProto | working | `mpp/collectors/telegram_updates.py`, `source_collector.py` |
| Album / media group | working | grouping by `media_group_id`, `forwardMessages` for multi-id |
| 📞 filter | working | `PHONE_EMOJI` check on text **or** caption |
| Duplicate prevention (ingest) | working | unique constraint + `IngestResult.created` |
| Per-destination tracking | working | one `deliveries` row per destination, independent status |
| Restart recovery | working | `StateManager.recover()` → `unknown_result`, never auto-resent |
| Ambiguous outcome | working | `publishing` → `unknown_result`; manual `resolve-unknown` only |
| FloodWait isolation | working | `accounts.flood_until`, scoped to the affected account |
| Serial sending | working | one claim per tick, one send at a time |
| Error history | working | `delivery_attempts` rows kept forever |
| One destination failing others | working | delivery rows are independent |

## 3. Gaps found (and fixed in this pass)

1. **No explicit send ceiling.** Spacing relied on `batch_gap_seconds = 15`.
   Setting it to `0.1` in `settings.toml` would make the app send aggressively;
   nothing clamped it, and no state survived a restart.
   → Added `mpp/core/rate_limiter.py` (persistent last-send + penalty, hard
   clamp `1..20` sends/minute, minimum 3 s interval).
2. **No adaptive slowdown.** FloodWait paused only the account; the base rate
   never changed, so the next account/round resumed at full speed.
   → Limiter raises the interval on FloodWait (never below `retry_after`) and
   halves it again after 5 clean successes.
3. **Backlog bursts after idle/outage.** A reconnect immediately resumed sends
   at the configured gap.
   → `send_idle_reset_seconds` + `send_resume_grace_seconds`: after a long
   idle the next send waits the grace period.
4. **Error classification was implicit.** Adapter errors were translated ad hoc
   (`TELEGRAM_400`, 5xx retry); permanent causes were not named, and nothing
   prevented a future adapter from returning `failed` for a permanent error.
   → Added `mpp/core/error_policy.py`: every code is `permanent` /
   `temporary` / `ambiguous`; permanent errors are **never** retried and are
   stored in `deliveries.error_class` and `delivery_attempts.error_class`.
5. **Not idempotent enqueue.** `QueueManager.enqueue` always created a new job.
   A duplicate collector flush would double-post the same message.
   → Enqueue reuses an active (`queued`/`running`) job for the message and adds
   only missing destinations.
6. **Silent “no route”.** A post matching no destination was recorded as
   `enqueued` / `NO_ROUTE`, which looks like a successful delivery.
   → Now `ignored` / `NO_ROUTE` plus a warning log (message is preserved).
6b. **A transient DB read failure could reset the pacing clock.** `RateLimiter`
   marked its state as loaded even when the persisted last-send could not be
   read, so a locked database at startup would allow an immediate burst.
   → On a read failure the limiter now assumes a send just happened, and
   retries the read on the next call.
7. **A crashing delivery could stall the loop.** An exception inside `process`
   left the row in `publishing` until the 10-minute lease expired.
   → Scheduler catches it, parks the row as `unknown_result` (ambiguous) and
   continues; one bad destination cannot stop the queue.
8. **No pre-migration backup.** Migrations altered the live SQLite file
   without a copy.
   → `Database.init` copies the DB (SQLite backup API, WAL-safe) to
   `data/backups/pre-migration-<timestamp>.db` whenever migrations are pending.
9. **Missing query indexes.** The claim/expiry path scanned by status alone.
   → Migration v5 adds `(status, not_before)` on deliveries and
   `(message_id, status)` on publication_jobs.
10. **No integrity check in `doctor`.**
   → *Not added in this pass* (see limitations); `PRAGMA quick_check` is safe
   to add next.

## 4. Deliberate safety decisions (unchanged)

* **No exactly-once promise.** If the process dies while a request is on the
  wire the result is unknowable; the row becomes `unknown_result` and only a
  manager may resolve it (`mpp resolve-unknown`).
* **Permanent errors stop, they do not retry.** A manager fixes the cause
  (re-add the bot, correct the chat id) and requeues explicitly.
* **Deleted source message is terminal** (`failed`) — retrying cannot work.
* **Mock mode is fully offline** and bypasses pacing (no Telegram limits).

## 5. Remaining limitations

1. A timeout/connection reset after the HTTP request left the machine is
   indistinguishable from “never sent”. It is parked as `unknown_result` and
   requires a human decision; the engine will not risk a duplicate.
2. Bot API keeps updates for at most 24 h; a longer collector outage loses
   posts upstream. Nothing local can recover content Telegram no longer holds.
3. Pacing is per machine process. Two instances are prevented by the named
   mutex (`SingleInstance`), not by the limiter itself.
4. `getChatMember` verdicts are cached (`permission_cache_seconds`); a bot
   removed mid-cache is only detected when the send itself fails.
5. The limiter is advisory against Telegram-side limits: it cannot prevent
   restrictions caused by account reputation or content.
6. `PRAGMA quick_check` and a WAL checkpoint are not yet part of `doctor`.
7. Concurrent work on this repository (customers/credits area) was in progress
   while this audit ran; this document covers the forwarding engine only.
