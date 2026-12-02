# AI_HANDOFF_GENERIC — Telegram Forwarder (mpp)

Model-agnostic handoff. Written so that any capable AI (Claude, GPT, Gemini,
Grok, etc.) can review the project and continue work without prior context.
Facts below were verified by direct repository inspection and a test run on
2026-11-28; do not assume older project reports are accurate.

---

## A. What this project is

A **local Windows desktop Telegram forwarder**. One manager bot uses the
**Telegram Bot API** (`getUpdates` long polling) to watch a source channel and
forwards posts whose text or caption contains the 📞 marker to many
destination groups/channels with `forwardMessage` / `forwardMessages`
(attribution and albums preserved).

Stack: Python 3.12, SQLAlchemy 2 + SQLite (WAL), stdlib `urllib` for HTTPS,
Tkinter desktop UI, a localhost dashboard (`127.0.0.1:8765`) with a token-guarded
POST API, a Persian admin-bot menu, encrypted backups, audit log, customer
credits/quotas, group-health monitoring.

Project root: `E:\Work\فوروارد تلگرام` (Persian folder name — quote paths).
Python venv: `.venv`. **No Git repository** (no history, no diff, no revert).

Size: `mpp/` ≈ 16.6k lines, `tests/` 40 files ≈ 5.3k lines, 244 passing tests.

---

## B. Hard constraints (do not violate)

1. Local Windows only. No VPS, cloud, remote server, or SaaS.
2. **Telegram Bot API only.** No Telethon, MTProto, personal account, phone
   login, QR login, `api_id`/`api_hash`, or user session.
3. No workflows for adding/attaching/importing phone numbers, user IDs or bots.
4. Never send real Telegram messages or perform real Telegram operations.
5. Keep mock mode; never arm live sending.
6. Never reset, delete or recreate the database. Back up before schema changes.
7. Never delete backups, files or data.
8. Never print, log or expose tokens/credentials.
9. Do not overwrite uncommitted work from other agents.
10. No new dependencies or architecture rewrites without justification.
11. Preserve working functionality; add tests for every change.

---

## C. Verified current state

| Item | Value |
|---|---|
| Database | `data/mpp.db`, SQLite WAL, `quick_check = ok`, no FK violations, no duplicate/orphan rows |
| Live DB schema | **version 4** |
| Code schema | **version 7** (migrations 5, 6 and 7 not applied yet) |
| Missing in live DB | `deliveries.error_class`, `delivery_attempts.error_class`, `customers`, `credit_transactions`, two queue indexes |
| Config | `mock_mode = false`, `bot_enabled = true`, `require_vpn_isolation = false`, no proxy |
| DB settings | `first_run_armed = true`, `global_stop = false` → live publishing would start |
| Telegram connectivity | last successful poll 2026-11-26; since then TLS `UNEXPECTED_EOF_WHILE_READING` / timeouts |
| Tests | `pytest --tb=no` → **244 passed**, ~33 s |
| Scheduled tasks | `MultiPlatformPublisher-Engine` and `-DailyBackup` are **not registered** |
| Live data | 139 deliveries: 120 `needs_manager_review` (115 `BOT_NOT_MEMBER`), 15 `pending`, 4 `published`; 117 destinations; 3 sources; 4 accounts |
| Extra sub-project | `saas/` (FastAPI + PostgreSQL + Docker + Telethon) — outside this app, violates project constraints if used |

---

## D. Architecture in one page

```
getUpdates → BotUpdatePoller (offset persisted) → telegram_updates (durable inbox)
→ TelegramBotCollector (albums by media_group_id + 2 s debounce, 📞 filter)
→ ContentEngine.ingest (dedup by source+message id, SHA-256 media)
→ RoutingEngine (enabled destinations, blocked titles, optional rotation)
→ QueueManager.enqueue (one active job per message; one delivery per destination)
→ Scheduler (strictly serial; waits for RateLimiter)
→ DeliveryManager (kill switch → preflight → getChatMember cached 1 h →
   forwardMessage/forwardMessages, else copy path with Formatter validation)
→ result classified: published | pending(retry) | needs_manager_review |
   failed(terminal) | unknown_result(never auto-resent)
→ deliveries/delivery_attempts + metrics + audit + credit debit hook
```

Key files: `mpp/app.py` (composition root), `mpp/cli.py` (62 subcommands),
`mpp/core/*` (engine), `mpp/collectors/*`, `mpp/platforms/telegram_bot.py`,
`mpp/database/{models,migrations,connection}.py`, `mpp/customers/service.py`,
`mpp/monitoring/health.py`, `mpp/admin/{bot,desktop,viewmodels}.py`,
`mpp/dashboard.py`. Full map: `PROJECT_AUDIT_REPORT/ARCHITECTURE_MAP.md`.

---

## E. Problems to fix, in priority order

Each item: symptom → evidence → required change → acceptance criteria → test.
Detailed evidence: `PROJECT_AUDIT_REPORT/BUGS_AND_SECURITY_FINDINGS.md`.

### P0-1 · Database schema mismatch (v4 vs v7)
- **Symptom:** code maps `Delivery.error_class` and `Customer`; the live DB lacks
  the column and both tables. Any process reading them before
  `Database.init()` fails with `no such column` / `no such table`.
- **Change:** take an encrypted backup; apply migrations 5, 6 and 7 through the
  existing `Database.init()` path (no destructive SQL); add schema version and
  `quick_check` to `mpp doctor`.
- **Accept:** schema = 6; columns/tables/indexes exist; `quick_check = ok`;
  `pre-migration-*.db` created; 244 tests green.
- **Test:** initialize twice (idempotent), assert columns and indexes.

### P0-2 · Project is armed for real publishing
- **Symptom:** `mock_mode=false`, `bot_enabled=true`, `first_run_armed=true`,
  VPN/proxy disabled.
- **Change:** print a mode banner (mode, armed, VPN, proxy); require an explicit
  confirmation/flag before real sends; keep mock and live paths testably
  separate. Do not silently change the owner's config.
- **Accept:** with `mock_mode=false` and not armed, zero sends.
- **Test:** extend `tests/test_first_run_gate.py`.

### P0-3 · Telethon/MTProto surface exists (policy violation)
- **Symptom:** `mpp/platforms/telegram_session.py`, `telegram_joiner.py`,
  CLI `auth`/`join-links`/`export-invites`, `api_id`/`api_hash`/`user_phone`
  config, Telethon optional dependency, `saas/` user session.
  The publishing path is Bot API only, but the surface violates project rules.
- **Change:** remove or fully disable it, including config fields, dependency
  and tests. Removing files needs owner approval; propose first.
- **Accept:** `grep -ri telethon mpp pyproject.toml requirements.txt` empty;
  `mpp --help` has no user-login commands; tests green.

### P1-4 · 120 deliveries stuck in `needs_manager_review`
- **Symptom:** 115 `BOT_NOT_MEMBER`, 4 `PERMISSION_DENIED`, 1
  `ADAPTER_UNAVAILABLE`; nothing re-checks membership automatically.
- **Change:** rate-limited, audited maintenance job that re-checks
  `getChatMember` for membership/permission errors and requeues only when now
  permitted. Never requeue `FORWARD_SOURCE_DELETED` or invalid destinations.
- **Accept:** fake adapter: denied → stays review; then permitted → pending;
  deleted source → never.
- **Test:** new unit test with a mock adapter.

### P1-5 · Customer balance/quota/status not enforced before sending
- **Symptom:** credits are debited only after a successful send
  (`app._on_delivery_published`); no balance/quota/status check exists in
  `DeliveryManager`, `QueueManager` or `Scheduler`; `suspend()` does not stop
  sending.
- **Change:** pre-send gate for destinations linked to a customer: suspended,
  `quota_limit>0 && quota_used>=quota_limit`, or `balance<=0` →
  `needs_manager_review` with `CUSTOMER_SUSPENDED` / `CUSTOMER_QUOTA_EXHAUSTED` /
  `CUSTOMER_NO_BALANCE`; no adapter call, no charge. Exactly-once debit after
  unblock.
- **Accept:** zero adapter calls when blocked; one debit after a successful send.
- **Test:** four unit tests with a temp DB and mock adapter.

### P1-6 · No data retention
- **Symptom:** only temporary media is cleaned; `metrics`, `audit_logs`,
  `telegram_updates`, `messages`, `media_assets`, `delivery_attempts` grow
  forever.
- **Change:** audited prune with `--dry-run`, conservative defaults, keep audit
  rows and active/terminal-recent data, only delete unreferenced media.
- **Accept:** old rows pruned per policy; recent/active untouched; dry-run
  changes nothing.
- **Test:** temp DB with old and new rows.

### P1-7 · Secret-handling weaknesses
- **Symptom:** dashboard token printed to stdout and embedded in served HTML;
  token compared with `!=`; `allow_plaintext_fallback = true`; runtime secrets
  may not be redacted.
- **Change:** no token printing by default (flag/env), `secrets.compare_digest`,
  document/disable plaintext fallback on Windows, register late secrets for
  redaction. Never print current secrets.
- **Accept:** default output contains no token; auth/redaction tests green.
- **Test:** dashboard POST without/with token; redaction after late registration.

### P1-8 · Desktop GUI lacks single-instance guard; refresh runs on the UI thread
- **Symptom:** only `cmd_run` takes `SingleInstance`; `cmd_gui` does not.
  `_tick` calls `app.status()` on the Tk thread.
- **Change:** GUI-scoped mutex; move DB/status queries to a worker thread and
  update via `after`.
- **Accept:** second GUI refuses politely; UI stays responsive.
- **Test:** headless guard test; existing desktop smoke tests green.

### P2-9 · Windows scheduled tasks are not registered
- **Evidence:** `register_tasks.ps1` defines Engine (AtLogOn) and DailyBackup
  (09:30); `schtasks /Query` finds neither.
- **Change:** guidance only (run `-WhatIf`, then register as the user who owns
  `master.key`). Do not change OS state without the owner present.

### P2-10 · Stale/cluttering artifacts
- Stale `MultiPlatformPublisher-v3.0.0-final.zip` (predates hardening),
  unused `groups.html`, dead `mpp/admin/local.py` / `local_manager.py`,
  duplicated Bale client, README command-count drift, `saas/` sub-project.
- **Change:** archive/reorganize and update docs; delete nothing without
  approval; leave the `saas/` decision to the owner.

### P3 · Optional
Retention of audit history policy, per-source routing fairness, standalone
`.exe` packaging, live Bale/Rubika verification behind flags, `mpp config-check`,
structured JSON logs.

---

## F. Do not touch without explicit approval

`data/**` (DB, keys, media, backups) · `config/settings.toml` · `saas/**` ·
`MultiPlatformPublisher-v3.0.0-final.zip` · `groups.html` · `.freebuff/**` ·
`mpp/platforms/telegram_session.py` (except approved removal) · any file being
edited by another agent.

---

## G. Testing rules

```bash
.venv/Scripts/python.exe -m pytest --tb=no
.venv/Scripts/python.exe -m pytest tests/test_engine_hardening.py -q
.venv/Scripts/python.exe -m mpp --help
```

- Never run `mpp run` against the armed live config.
- Never point tests at the real `data/mpp.db`; use fixtures or a disposable copy
  (copy the DB together with `-wal` and `-shm`).
- Do not weaken or delete tests to make a build pass.
- Do not send real Telegram messages.
- Report exactly which checks ran and which could not run.

---

## H. What to return before writing code

1. A short understanding of the architecture and the send pipeline.
2. A step-by-step plan for **P0-1 only** (the others depend on the schema).
3. The exact files you will modify and what changes in each.
4. The tests you will add.
5. Open questions/decisions (e.g. removing Telethon, fate of `saas/`).

Then wait for approval. If you have no repository/file access, say which files
you need (start with `mpp/app.py`, `mpp/core/delivery_manager.py`,
`mpp/database/migrations.py`, `mpp/database/models.py`, `mpp/customers/service.py`,
`tests/conftest.py`) and do not guess their contents.

---

## I. Definition of done

Minimal change + at least one new/updated test + full suite green + no secret
printed/logged + no real Telegram operation + additive, backed-up DB change +
a report listing modified files, rationale, test results and remaining limits.
