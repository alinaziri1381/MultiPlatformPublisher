# PROJECT_OVERVIEW

Audit date: 2026-11-28 · Auditor: independent full-repository inspection
Project root: `E:\Work\فوروارد تلگرام` (contains a Persian folder name; quote paths in scripts)
Version control: **none** — `git rev-parse` reports “not a git repository”.

## 1. What this product is

A **local Windows desktop Telegram forwarder**. One manager bot (Telegram Bot
API, HTTPS long polling) watches a source channel, collects posts whose text or
caption contains the 📞 marker, and forwards the original post to many
destination groups/channels.

Design intent (from README and code):

* Local-first; no VPS, no cloud, no inbound webhook, no public port.
* Bot API only — no personal account on the publishing path.
* Real Telegram `forwardMessage`/`forwardMessages` so attribution and albums
  survive; no rewriting of content.
* Durable SQLite queue with per-destination tracking, no silent message loss.
* Conservative send pacing, FloodWait handling, ambiguous-result protection.
* Local owner tooling: Tkinter desktop “control room”, a localhost dashboard,
  a Persian admin bot menu, encrypted backups, audit log.
* Newer additions: customer credit accounts/quotas, group-health monitoring,
  pause/resume forwarding.

A separate `saas/` sub-project (FastAPI + PostgreSQL + Docker + Telethon
user-session diagnostics) also lives in the repository. It is **not** part of
the Windows forwarder and contradicts several constraints of this project.

## 2. Runtime state found on the machine

| Item | Observed value |
|---|---|
| Python | 3.12.10 (`.venv` at project root) |
| Main entry | `python -m mpp` → `mpp/cli.py:main` (62 subcommands) |
| Desktop entry | `python -m mpp gui` → `mpp/admin/desktop.py:launch` (Tkinter) |
| Dashboard | `python -m mpp dashboard` → `mpp/dashboard.py` bound to `127.0.0.1:8765` |
| Database | `data/mpp.db` (SQLite, WAL, 401,408 bytes, `quick_check = ok`) |
| **Live DB schema** | **version 4** (`initial, account_flood_until, source_collector_account, telegram_updates_inbox`) |
| **Code schema** | **version 7** (adds `error_class`, queue indexes, customers/credits) |
| Config mode | `app.mock_mode = false`, `telegram.bot_enabled = true` → **live layout** |
| First real run | `first_run_armed = true` (in DB `settings`) → live sending would start |
| Global stop | `global_stop = false` |
| VPN kill switch | `require_vpn_isolation = false` (direct connection) |
| Proxy | `proxy_url` empty |
| Auth data | bot token **not** in `settings.toml` (empty); encrypted tokens in `bots` table with a local `data/keys/master.key` |
| Plaintext fallback | `security.allow_plaintext_fallback = true` |
| Scheduled tasks | **not registered** (`schtasks` finds no `MultiPlatformPublisher-*`) |
| Tests | `pytest` → **244 passed, 0 failed**, ~33 s |
| Backups | 2 encrypted files (`data/backups/*.enc`), last 2026-11-26 15:29 |

DB snapshot (read-only copy): 4 accounts (1 mock, 2 enabled Telegram bots,
1 disabled), 117 destinations (116 enabled: 1 mock + 115 Telegram),
3 sources (1 mock, 1 disabled Telegram, 1 permitted Telegram), 139 deliveries
(**120 `needs_manager_review`**, 15 `pending`, 4 `published`), 6 jobs
(4 completed, 2 partial), 31 audit rows, 202 metric samples, 3 collected
updates. Top error: `BOT_NOT_MEMBER` ×115, `PERMISSION_DENIED` ×4,
`ADAPTER_UNAVAILABLE` ×1.

Last bot poll (2026-11-26 13:44 UTC): TLS failure
`SSL: UNEXPECTED_EOF_WHILE_READING`; 6 consecutive failures. The collector has
not successfully polled since. There is no proxy configured.

## 3. Honest status summary

**Genuinely implemented and exercised by the test suite**

* Bot API collector with a durable update inbox, offset persistence, album
  grouping/debounce, 📞 filter, deduplication.
* Persistent queue, per-destination deliveries, serial scheduler, adaptive
  rate limiting, permanent/temporary error taxonomy, ambiguous-result parking,
  restart recovery, independent destination failures.
* Encrypted credential storage (AES-256-GCM, DPAPI on Windows), log redaction,
  encrypted backups + restore with forced `GLOBAL_STOP`.
* Localhost dashboard with session token; Tkinter desktop pages; Persian admin
  bot menu; group-health aggregation; customers/credit ledger and quota fields.

**Implemented but not verified end-to-end**

* Customer quota **enforcement** — no code path blocks sending for a suspended
  customer or an exhausted/negative balance. Charging happens after success.
* Remaining-credit notifications (need a live admin bot and a notify group).
* Encrypted backup **restore** (unit-level behaviour only; never restored on
  real data during this audit).
* Windows Task Scheduler registration (scripts exist, tasks absent).
* Bale and Rubika adapters (feature-toggled off, no live test).

**Missing or intentionally blocked**

* Instagram publishing (blocked by the “no external staging” policy).
* Any automatic recovery for `needs_manager_review` deliveries; a manager must
  fix the cause and approve — 120 deliveries are currently parked this way.
* Data retention/cleanup for metrics, audit log, collected updates, messages.

**Dangerous current configuration (do not change silently)**

The repository is configured for **real** publishing (`mock_mode=false`,
`bot_enabled=true`, `first_run_armed=true`). Any `python -m mpp run` with a
valid token and reachable Telegram would publish. All audit testing was
performed in mock mode/temp databases only.

## 4. Constraints this audit treated as binding

Bot API only; local only; no phone/API ID/API-hash workflows; no real Telegram
operations; no DB reset; no deletion of files or backups; no secret exposure;
do not overwrite other agents’ work; no dependency changes; no architectural
rewrite. Code exists in the repo that violates the “no Telethon/MTProto”
constraint (see `BUGS_AND_SECURITY_FINDINGS.md`, B-03); it is reported, not
removed, because removal was not authorized.

## 5. Where the truth lives

* Behavioural source of truth: `mpp/` Python code (16,618 lines) plus
  `tests/` (40 files, 5,353 lines).
* Documents under `docs/` and the root `README.md` are historical/aspirational
  in places (e.g. `README` promises 47 commands; the CLI now has 62).
  `ENGINE_AUDIT.md` and `ENGINE_OPERATIONS.md` describe the hardened engine
  and match the current code.
* `MultiPlatformPublisher-v3.0.0-final.zip` (2026-11-24) predates the engine
  hardening, customers/credits and desktop UI; do not treat it as current.
