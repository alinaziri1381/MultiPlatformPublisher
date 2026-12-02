# ARCHITECTURE_MAP

## 1. Entry points

| Entry | File | What it does |
|---|---|---|
| `python -m mpp <cmd>` | `mpp/__main__.py` → `mpp/cli.py:main` | 62 subcommands; `cmd_*` functions build `App` and perform one action |
| `mpp run` (engine) | `mpp/cli.py:79 cmd_run` | Named mutex `Global\MultiPlatformPublisher`; builds `App`; `asyncio.run(_run_app(app))` |
| `mpp gui` (desktop) | `mpp/cli.py:1319 cmd_gui` → `mpp/admin/desktop.py:launch` | Tkinter control room; **no** single-instance mutex; does not start the publisher |
| `mpp dashboard` | `mpp/cli.py` → `mpp/dashboard.py:DashboardServer` | Localhost HTTP + JSON API guarded by `X-MPP-Token`; prints token |
| `mpp bot-menu` | `mpp/cli.py` | Admin bot helpers |
| Console script | `pyproject.toml: [project.scripts] mpp = "mpp.cli:main"` | Same CLI after `pip install -e .` |

## 2. Composition root — `mpp/app.py` (`App.__init__`)

`App` is the only composition root. Construction order:

1. `ensure_dirs(config)`; logging with secret redaction (`mpp/logging_setup.py`).
2. `MasterKeyManager(...).load_or_create()` → `CryptoBox` (AES-256-GCM; DPAPI on Windows).
3. `Database(url)` → `db.init()` (create_all + versioned migrations + pre-migration backup).
4. `CredentialStore` (encrypted bot tokens / platform credentials).
5. `_resolve_admin_bot_token()` — fixed manager-bot identity (never “first bot”).
6. `MediaStorage`, `TempManager`, `build_adapters(...)`.
7. `Metrics`, `ContentEngine`, `RoutingEngine`, `QueueManager`, `RateLimiter`,
   `StateManager`.
8. `DeliveryManager` (+ `on_published` accounting hook), `Scheduler`
   (+ `publish_gate`, `kill_switch`, `rate_limiter`).
9. `TelegramBotCollector`, `BackupManager`.
10. `AdminBot` (if `bot_enabled` + token + `admin_ids`), `BotUpdatePoller`
    (single `getUpdates` owner), extra `panel_pollers` per additional bot account.
11. `CustomerService`, `GroupHealthService`.

Key methods: `run_forever()`, `init_defaults()`, `ingest_message()`,
`create_source()/create_destination()`, `review_rows()`,
`approve_delivery()/approve_job_deliveries()`, `unknown_rows()`,
`resolve_unknown_delivery()`, `create_backup()`, `doctor()`, `status()`,
`pause_forwarding()/resume_forwarding()`, `flush_credit_notices()`,
`export_executive_report()`.

## 3. Message pipeline (the core)

```
Telegram Bot API getUpdates (HTTPS long poll, urllib / optional SOCKS5)
   │  BotUpdatePoller (mpp/collectors/telegram_updates.py)
   │  · offset persisted in settings (`telegram:…:telegram_update_offset`)
   │  · every channel_post written to telegram_updates BEFORE offset advance
   ▼
TelegramBotCollector (mpp/collectors/source_collector.py)
   │  · source matched by chat id / @username / bare id
   │  · album = rows sharing media_group_id, debounce 2 s
   │  · 📞 filter on text or caption (PHONE_EMOJI)
   ▼
ContentEngine.ingest (mpp/core/content_engine.py)
   │  · unique(source_id, source_message_id) → duplicate-safe
   │  · media written to data/media/storage with SHA-256 dedup
   │  · SourceCheckpoint / SourceGap bookkeeping
   ▼
RoutingEngine.routes_for (mpp/core/routing_engine.py)
   │  · enabled destinations, accepted-source filter, blocked-title keywords
   │  · optional rotation limit (max_destinations_per_job, cursor in settings)
   ▼
QueueManager.enqueue (mpp/core/queue_manager.py)
   │  · publication_jobs (one active job per message; idempotent)
   │  · one deliveries row per destination; unique(job, destination, operation)
   ▼
Scheduler.run_tick (mpp/core/scheduler.py)
   │  · single in-flight send system-wide
   │  · waits for RateLimiter.delay_seconds() before claiming
   │  · claims with a single UPDATE … RETURNING (SQLite)
   │  · catches crashes → unknown_result, keeps going
   ▼
DeliveryManager.process (mpp/core/delivery_manager.py)
   │  · loads message/media/source, resolves account-specific adapter
   │  · kill switch → release claim without spending an attempt
   │  · preflight → getChatMember permission (cached 1 h)
   │  · real forward when Telegram + forward_mode=forward + source readable
   │  · otherwise copy path with Formatter validation (no silent truncation)
   ▼
TelegramBotAdapter (mpp/platforms/telegram_bot.py)
   │  · forwardMessage / forwardMessages / sendMessage / sendPhoto /
   │    sendDocument / sendMediaGroup, JSON + multipart over urllib
   ▼
Result classification (mpp/core/error_policy.py + platforms_result)
   │  · published → deliveries.published, remote_id
   │  · temporary → pending with not_before (max 5 attempts)
   │  · permanent → needs_manager_review (or failed if terminal)
   │  · ambiguous → unknown_result (never auto-resent)
   ▼
deliveries / delivery_attempts (+ error_class) · metrics · audit · credit hook
```

## 4. Concurrency and timing model

* One asyncio loop. Blocking DB calls are wrapped in `asyncio.to_thread`.
* `Scheduler` is strictly serial: at most one adapter call in flight.
* Delivery pacing: `RateLimiter` (persisted `last_sent_at` + penalty) is the
  single authority; batch gaps in `Scheduler.run_forever` add additional rest.
* FloodWait suspends only the owning account (`accounts.flood_until`).
* `run_forever()` starts tasks: scheduler, maintenance (expire TTL, reap stale
  claims, temp cleanup, auto-backup, collector flush), collector flush loop,
  credit-notice loop, bot poller, extra panel pollers.
* Shutdown: SIGINT/SIGTERM → `scheduler.request_stop()` → graceful drain bounded
  by `drain_grace_seconds` → tasks cancelled → `allow_sleep()`.

```mermaid
flowchart LR
  TG[(Telegram Bot API)] -->|getUpdates| P[BotUpdatePoller]
  P -->|durable rows| TU[(telegram_updates)]
  TU --> C[TelegramBotCollector]
  C -->|📞 filter, albums| CE[ContentEngine]
  CE --> DB[(SQLite)]
  CE --> R[RoutingEngine]
  R --> Q[QueueManager]
  Q --> S[Scheduler]
  S -->|claim| D[DeliveryManager]
  D -->|forward/send| A[TelegramBotAdapter]
  A --> TG
  D -->|status, error_class| DB
  D -->|published| CU[CustomerService credit]
  S -->|stop/drain| ST[StateManager]
  U[Desktop / Dashboard / AdminBot] -->|read + audited writes| DB
```

## 5. Subsystem reference

| Area | Files / classes | Notes |
|---|---|---|
| Config | `mpp/config.py` (frozen dataclasses, TOML + env overrides) | `MPP_*` env wins where implemented |
| DB | `mpp/database/connection.py`, `models.py` (29 models), `migrations.py` | WAL, FK ON, busy_timeout 10 s, versioned migrations |
| Security | `security/crypto.py`, `dpapi.py`, `store.py`, `key_escrow.py`, `single_instance.py` | AES-256-GCM + AAD per account; named mutex |
| Queue/delivery | `core/queue_manager.py`, `core/delivery_manager.py`, `core/scheduler.py`, `core/rate_limiter.py`, `core/error_policy.py` | hardened |
| Content | `content_engine.py`, `formatter.py`, `media/` | dedup, validation, resize |
| Collectors | `collectors/telegram_updates.py`, `source_collector.py`, `links.py`, `join_governor.py` | join governor + Telethon joiner exist |
| Platforms | `platforms/telegram_bot.py`, `mock.py`, `bale.py`, `rubika.py`, `instagram.py`, `telegram_session.py`, `telegram_joiner.py`, `proxy.py` | session/joiner violate bot-only constraint |
| Admin | `admin/bot.py` (Telegram menu), `admin/desktop.py` (Tkinter), `admin/viewmodels.py`, `admin/local*.py` (unused) | desktop reads through App |
| Monitoring | `monitoring/health.py` (GroupHealthService) | group status, error feed, DB health |
| Customers | `customers/service.py` (CustomerService) | ledger, quota fields, notices |
| Backup | `backup/manager.py` | encrypted dump, retention, restore helper in `app.py` |
| Dashboard | `dashboard.py` (~750 lines incl. embedded HTML/JS) | localhost + token POST |
| CLI | `cli.py` (2,224 lines) | 62 subcommands |
| Tests | `tests/` 40 files | pytest, mock-only |

## 6. Shutdown and restart behaviour

`StateManager.recover()` runs at engine start: any `publishing` row becomes
`unknown_result` (“automatic resend is forbidden”), TTL-expired jobs become
`stopped`. Pending rows survive. The scheduler re-reads pacing state from the
database. Maintenence loop reaps claims older than `claim_lease_seconds`.

## 7. External boundaries

* Outbound HTTPS to `api.telegram.org` (or `telegram.api_base`) via urllib;
  optional SOCKS5/HTTP proxy.
* Outbound HTTPS to Bale/Rubika endpoints only if enabled (they are not).
* Localhost HTTP dashboard; no inbound public listener.
* No databases other than SQLite; no message queue service; no cloud storage.
* `saas/` (separate) would need PostgreSQL + Docker + FastAPI if ever used.
