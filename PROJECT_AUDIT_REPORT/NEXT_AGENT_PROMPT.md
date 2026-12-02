# HANDOFF PROMPT — Telegram Forwarder (MultiPlatformPublisher v3 / “mpp”)

You are a senior Python engineer and Telegram Bot API specialist continuing
work on an **existing local Windows application**. Read this whole prompt
before touching anything. It is self-contained; the previous conversation is
not available to you.

---

## 1. What the application is

A local Windows desktop Telegram forwarder with a single manager bot:

* Watches one Telegram **source channel** through Bot API `getUpdates` long
  polling (the bot must be an admin of that channel).
* Collects channel posts whose text **or caption** contains the 📞 marker.
* Forwards the original message (with attribution, preserving albums) to many
  destination groups/channels where the bot can post.
* Stores everything in local SQLite, with a durable queue, per-destination
  delivery state, error history, encrypted backups, audit log.
* Owner interfaces: CLI (62 subcommands), Tkinter desktop “control room”,
  localhost dashboard (`127.0.0.1:8765`, token-guarded POST API), Persian admin
  bot menu, and Prometheus text output.
* Newer features: customer credit accounts/quotas (owner-managed records, no
  phone numbers), group-health monitoring, pause/resume forwarding.

Root: `E:\Work\فوروارد تلگرام` (the folder name is Persian — quote paths).
Python 3.12.10 in `.venv`. No Git repository at audit time.

## 2. Non-negotiable constraints

1. Local Windows only. No VPS, cloud, remote server, or SaaS infrastructure.
2. Telegram **Bot API only**. No Telethon, no MTProto, no personal account,
   no phone login, no QR login, no `api_id`/`api_hash`, no user session.
   (The repo still contains such code — see §6, B-03. Do not extend it; removal
   requires the owner’s approval.)
3. No workflows for adding/attaching/importing phone numbers, user IDs or bots.
4. Never send real Telegram messages or perform real Telegram operations during
   development unless the owner explicitly authorizes that exact action.
5. Keep mock mode on; do not arm live sending.
6. **Never reset, delete or recreate the database.** Back up before any schema
   change. Never delete backups or files.
7. Never print, log, commit or expose bot tokens, credentials or secrets.
8. Do not overwrite uncommitted work of other agents. Check file mtimes/content
   before editing; keep edits minimal and reversible.
9. No new dependencies or architectural rewrites without justification.
10. Preserve all existing working functionality; add tests for every fix.
11. Windows/Git-Bash environment: use POSIX syntax, forward slashes, 127.0.0.1
    only, no `sudo`, no `0.0.0.0`.

## 3. Current runtime state (verified at audit time)

| Item | Value |
|---|---|
| Live DB | `data/mpp.db`, SQLite WAL, 401 KB, `quick_check = ok` |
| Live DB schema | **version 4**; `customers`, `credit_transactions`, `deliveries.error_class` are **missing** |
| Code schema | **version 7** (migrations 5, 6 and 7 pending) |
| Config | `mock_mode = false`, `bot_enabled = true`, `require_vpn_isolation = false`, `proxy_url` empty |
| DB settings | `first_run_armed = true`, `global_stop = false` → **live publishing would start** |
| Telegram connectivity | last successful poll 2026-11-26; since then TLS `UNEXPECTED_EOF_WHILE_READING` / timeouts |
| Backups | 2 encrypted files in `data/backups/` |
| Scheduled tasks | **not registered** |
| Tests | `244 passed`, ~33 s, exit 0 |
| Live data | 139 deliveries: 120 `needs_manager_review` (115 `BOT_NOT_MEMBER`), 15 `pending`, 4 `published`; 117 destinations; 3 sources; 4 accounts |

Do not “fix” the live mode or database by guessing. Coordinate with the owner.

## 4. Code map (what to read first)

```
mpp/app.py                     composition root (1973 lines): App wiring, status,
                               backup/restore, maintenance loops, credit hook
mpp/cli.py                     CLI (2224 lines, 62 subcommands; entry: main)
mpp/config.py                  frozen dataclasses + TOML/env loading
mpp/database/
  models.py                    29 models / 28 tables (SQLAlchemy 2)
  migrations.py                versioned migrations 1..6, pre-migration backup
  connection.py                SQLite WAL, FK, busy_timeout; Database.init()
mpp/core/
  content_engine.py            ingest, dedup, gaps, checkpoints
  routing_engine.py            destination selection, rotation, blocked titles
  queue_manager.py             enqueue (idempotent), atomic claim, expire, reap
  delivery_manager.py          send/forward decision, formatter, error result
  error_policy.py              permanent / temporary / ambiguous classification
  rate_limiter.py              persisted pacing + adaptive penalty (5/min default)
  scheduler.py                 serial tick, windows, drain, rate gate
  state_manager.py             recovery, global stop, forwarding pause, audit
  formatter.py, capacity.py, metrics.py
mpp/collectors/
  telegram_updates.py          single getUpdates owner, offset persistence
  source_collector.py          durable inbox, albums, 📞 filter, enqueue
  links.py, join_governor.py
mpp/platforms/
  telegram_bot.py              Bot API client (forward/send/sendMediaGroup/...)
  mock.py, bale.py, rubika.py, instagram.py, proxy.py
  telegram_session.py          Telethon — FORBIDDEN PATH, do not extend
  telegram_joiner.py           Telethon joiner — FORBIDDEN PATH
mpp/customers/service.py       credits ledger, quotas, notices
mpp/monitoring/health.py       group health, error feed, DB health
mpp/admin/bot.py               Persian admin bot (buttons, review, emergency)
mpp/admin/desktop.py           Tkinter control room (1451 lines, 5 pages)
mpp/admin/viewmodels.py        UI-agnostic view models
mpp/dashboard.py               localhost dashboard + embedded HTML/JS
mpp/security/                  crypto (AES-GCM), DPAPI, key escrow, mutex
mpp/backup/manager.py          encrypted backup + retention
tests/                         40 files, mock-only
scripts/windows/               install/register/start/unregister (.ps1/.bat)
```

Read `PROJECT_AUDIT_REPORT/ARCHITECTURE_MAP.md` for the full pipeline diagram.

## 5. How the pipeline works (short)

`getUpdates` → `telegram_updates` (durable, offset stored before advancing) →
collector groups albums and filters 📞 → `ContentEngine.ingest` (dedup by
`(source_id, message_id)`, SHA-256 media) → `RoutingEngine` picks enabled
destinations → `QueueManager.enqueue` creates one job + one delivery per
destination (idempotent per active message) → `Scheduler` claims one delivery
serially after the rate limiter allows it → `DeliveryManager` checks kill
switch, preflight, `getChatMember` permission (cached 1 h), then
`forwardMessage`/`forwardMessages` for Telegram (or the copy path with
`sendMessage`/`sendPhoto`/`sendDocument`/`sendMediaGroup`) → result classified:
published / pending(retry, max 5) / needs_manager_review / failed(terminal) /
unknown_result(never auto-resent). On success `_on_delivery_published` debits
one customer credit (`UNIQUE(delivery_id)` makes it idempotent).

## 6. Findings you must address (from the audit)

Severity and evidence are in `BUGS_AND_SECURITY_FINDINGS.md`. Summary:

* **B-01 HIGH** Live DB is schema v4 while code is v7. Any process that reads
  `Delivery.error_class` or `Customer` before `Database.init()` fails. Apply
  migrations deliberately, with a backup, and verify.
* **B-02 HIGH** The checkout is armed for real publishing (`mock_mode=false`,
  `bot_enabled=true`, `first_run_armed=true`, VPN isolation off). Make live mode
  explicit and require confirmation; do not silently change the owner’s config.
* **B-03 HIGH (policy)** Telethon/MTProto user-session code and `api_id`/
  `api_hash`/phone config exist (`mpp/platforms/telegram_session.py`,
  `telegram_joiner.py`, CLI `auth`/`join-links`/`export-invites`, Telethon extra).
  Publishing path is Bot API, but the surface violates project rules. Removal
  needs owner approval.
* **B-04 MEDIUM** 120 deliveries parked in `needs_manager_review`
  (`BOT_NOT_MEMBER`); nothing re-checks membership or requeues automatically.
* **B-05 MEDIUM** Customer balance/quota/status are **not enforced** before
  sending; credits are debited only after success. `suspend()` has no effect on
  sending.
* **B-06 MEDIUM** No retention for metrics/audit/inbox/messages/media → unbounded
  growth.
* **B-07 MEDIUM** `allow_plaintext_fallback=true`; dashboard token printed to
  stdout and embedded in the page; token compare is not constant-time; runtime
  secrets may not be redacted.
* **B-08 MEDIUM** The Tkinter GUI does not take the single-instance mutex; it can
  run alongside the engine.
* **B-09 MEDIUM** Windows autostart/backup scheduled tasks are not registered.
* **B-10..B-16 LOW/INFO** Stale zip and `groups.html`, dead
  `admin/local*.py`, duplicated Bale client, README count drift, `saas/`
  sub-project (FastAPI/Postgres/Docker/Telethon) contradicts constraints,
  rate-limit wait can block `run_once` up to 1 h, no version control.

## 7. Work order (do not reorder without reason)

1. **Snapshot and version control**: create a baseline (git init if the owner
   agrees) so changes are reversible. Never commit `data/`, `config/settings.toml`,
   `.env`, backups.
2. **T-01** Apply DB migrations v4→v7 with an encrypted backup; verify schema,
   columns, indexes, `quick_check`; add schema info to `doctor`.
3. **T-02** Make live mode explicit (banner + confirmation); ensure unarmed live
   mode sends nothing.
4. **T-03** Telethon/MTProto removal — only with explicit owner approval.
5. **T-05** Pre-send customer balance/quota/status gate + tests.
6. **T-06** Membership/permission re-check and safe requeue (never for deleted
   source).
7. **T-08** Secrets hardening; **T-09** retention; **T-10** GUI lock/threading.
8. **T-07** Register Windows tasks with the owner present.
9. P2/P3 polish (docs, doctor, pacing UX, archive stale artifacts).

Full task cards with acceptance criteria are in `REMAINING_WORK.md`.

## 8. Testing rules

```bash
# safe, offline, uses temp DBs; run after every change
.venv/Scripts/python.exe -m pytest --tb=no

# focused
.venv/Scripts/python.exe -m pytest tests/test_engine_hardening.py -q
.venv/Scripts/python.exe -m pytest tests/test_customers_credit.py -q

# CLI surface
.venv/Scripts/python.exe -m mpp --help
```

* Never run `mpp run` against the live config while it is armed.
* Never point tests at `data/mpp.db`; use fixtures (`tests/conftest.py`) or a
  disposable copy.
* For DB inspection, copy `data/mpp.db` **and** `-wal`/`-shm` to a temp folder.
* Do not weaken or delete tests to make a build pass. If a test encodes a bug,
  change it only with a documented reason and a replacement test.
* Report exactly which checks ran and which could not run.

## 9. Files you may change vs. must not touch

**May change** the specific files named in the task card you are executing;
new modules under `mpp/`; new tests; docs under `PROJECT_AUDIT_REPORT/` or
`docs/` (do not overwrite existing docs; append).

**Must not touch without explicit approval**
`data/**` (database, keys, media, backups), `config/settings.toml`,
`saas/**`, `MultiPlatformPublisher-v3.0.0-final.zip`, `groups.html`,
`mpp/platforms/telegram_session.py` (except removing it with approval),
`.freebuff/**`, and any file currently being edited by another agent
(check mtimes; the working tree has been edited concurrently before).

## 10. Definition of done for each task

* Code change is minimal and matches existing conventions.
* At least one automated test covers the new behaviour (or a clear, documented
  reason why it cannot).
* Full suite green: `pytest --tb=no` → 0 failures.
* No secret printed, logged, or committed; no real Telegram call.
* Database changes are additive, backed up first, and idempotent.
* A short report lists: files changed, what changed and why, tests run with
  results, remaining limitations, and anything the owner must do manually
  (e.g. registering scheduled tasks, rotating a token).
