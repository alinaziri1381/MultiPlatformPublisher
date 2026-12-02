# ENGINE_OPERATIONS — running the forwarding engine safely

Local Windows app, Telegram Bot API only. No VPS, no cloud, no personal
account/session, no web admin panel. Default state is mock mode with live
sending disabled.

## 1. Send pacing (the only place speed is decided)

`config/settings.toml`, `[scheduler]`:

```toml
max_sends_per_minute = 5      # hard-clamped to 1..20 by the engine
adaptive_slowdown = true      # FloodWait raises the interval, successes decay it
send_idle_reset_seconds = 300 # idle longer than this = "resuming"
send_resume_grace_seconds = 30
batch_size = 5
batch_gap_seconds = 15.0
inter_batch_gap_seconds = 60.0
```

Effective spacing is `max(60 / max_sends_per_minute, penalty)`, and never less
than 3 seconds. With the defaults that is one send every 12 s or slower; the
batch gaps (15 s / 60 s) still apply on top, so the real cadence is the slower
of the two.

What the limiter guarantees:

* one send in flight at a time (serial scheduler),
* the last-send timestamp is persisted in the `settings` table, so restarting
  the process does **not** allow an immediate burst,
* FloodWait sets the penalty to at least Telegram's `retry_after` (doubling on
  repeats, capped at 1 hour),
* after an outage/idle the first send waits the resume grace,
* mock mode bypasses pacing entirely (offline).

Nothing here guarantees immunity from Telegram restrictions. It only guarantees
the app never exceeds the configured rate.

## 2. Delivery states

| State | Meaning | Automatic retry |
|---|---|---|
| `pending` | queued (maybe waiting `not_before`) | — |
| `publishing` | claimed, one is in flight | no |
| `published` | confirmed by Telegram (remote message id stored) | — |
| `failed` | terminal: source message deleted, or attempts exhausted | no |
| `needs_manager_review` | permanent error (permission, bot removed, invalid chat, content too large) | no |
| `unknown_result` | the request may or may not have been delivered | **never** |
| `stopped` | cancelled by a manager / TTL | no |

`error_class` on each delivery (and each attempt row) is `permanent`,
`temporary` or `ambiguous`. `permanent` and `ambiguous` are never retried.

## 3. Error handling cheatsheet

| Cause | Code | Result | Action |
|---|---|---|---|
| Telegram 429 | `FLOOD_WAIT` | `pending`, `not_before = now + retry_after` | wait; the account is paused too |
| Telegram 5xx | `TELEGRAM_SERVER_ERROR` | retried up to 5 attempts | wait |
| Chat not found / invalid id | `DESTINATION_INVALID` | `needs_manager_review` | disable or fix the destination, then approve |
| Bot not a member / kicked / blocked | `BOT_REMOVED` | `needs_manager_review` | add the bot back, then approve |
| No posting rights | `PERMISSION_DENIED` / `BOT_NOT_ADMIN` | `needs_manager_review` | grant admin/send rights |
| Source message deleted | `FORWARD_SOURCE_DELETED` | `failed` (terminal) | nothing to retry |
| Timeout after the wire | `ADAPTER_EXCEPTION` / `SIMULATED_TIMEOUT` | `unknown_result` | check the destination, then `resolve-unknown` |
| Crash mid-send | `INTERRUPTED_BY_RESTART` / `STALE_CLAIM` | `unknown_result` | check, then `resolve-unknown` |

Approve/reject a held delivery only after fixing the cause:

```bash
python -m mpp review
python -m mpp approve <delivery_id>
python -m mpp reject <delivery_id>
python -m mpp unknown
python -m mpp resolve-unknown <id> --decision confirmed_sent
python -m mpp resolve-unknown <id> --decision confirmed_not_sent
python -m mpp resolve-unknown <id> --decision stop
```

## 4. Restart / outage recovery

1. Stop the process cleanly (Ctrl+C); the scheduler drains in-flight work for up
   to `drain_grace_seconds`.
2. On start, `StateManager.recover()` moves any `publishing` row to
   `unknown_result` — it is never re-sent automatically.
3. Pending deliveries stay pending. Jobs never expire unless a TTL is
   explicitly set.
4. After a long outage the first send waits the resume grace, then the normal
   interval applies. There is no burst.
5. Bot API only retains updates for 24 h; posts published to the source during
   a longer outage cannot be recovered by the collector.

## 5. Database safety

* Migrations are additive and versioned (`schema_migrations`).
* Before applying pending migrations, `Database.init` writes
  `data/backups/pre-migration-YYYYMMDD-HHMMSS.db` using the SQLite backup API
  (WAL-safe). If that copy fails, startup fails loudly instead of migrating.
* New indexes (v5): `deliveries(status, not_before)`,
  `publication_jobs(message_id, status)`.
* New nullable columns (v5): `deliveries.error_class`,
  `delivery_attempts.error_class`.
* Nothing in this pass drops a table, column, or row. Existing data is preserved.
* Encrypted backups remain the long-term mechanism: `python -m mpp backup`.

## 6. Observability

* `python -m mpp doctor` now prints `rate_limit` (interval, penalty, last send)
  next to DB/WAL/bot status.
* `python -m mpp status` includes `rate_limit`.
* `delivery_attempts` keeps every attempt with its `error_class`.
* Prometheus output: `python -m mpp dashboard` exposes `/metrics`; counters
  include `delivery_published`, `delivery_failed`,
  `delivery_needs_manager_review`, `delivery_unknown_result`, `flood_wait`.

## 7. Test suite

```bash
python -m pytest -q
```

New regression tests live in `tests/test_engine_hardening.py` (error taxonomy,
pacing math/adaptivity/persistence, idempotent enqueue, permanent-not-retried,
migration columns/indexes, pre-migration backup) and
`tests/test_platforms.py` (Telegram error translation).

`test_live_mode_enforces_real_spacing_between_sends` is the integration test:
it builds a non-mock-mode app (pacing enabled, batch sleeps set to zero so any
gap can only come from the limiter), queues two posts, and measures the real
wall-clock gap between the two sends (>= 3 s at 20 sends/minute). The adapter
is local, so no Telegram request is made.

## 8. Turning live sending on (deliberately manual)

1. Keep `mock_mode = true` until `python -m mpp dry-run` looks right.
2. Register the single manager bot and set `telegram.bot_enabled = true`.
3. Set `app.mock_mode = false`, then approve the first real run:
   `python -m mpp arm`.
4. Watch `python -m mpp status` and the panel; start with the default
   5 sends/minute.
