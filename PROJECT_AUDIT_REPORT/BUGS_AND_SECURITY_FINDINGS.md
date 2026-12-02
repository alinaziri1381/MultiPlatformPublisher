# BUGS AND SECURITY FINDINGS

Severity: CRITICAL / HIGH / MEDIUM / LOW / INFO. Every item below was observed
in the repository, the live database copy, the logs, or the test run — nothing
here is speculative. Line numbers were valid at audit time and may drift.

---

## B-01 · HIGH · Live database schema is behind the code (v4 vs v7)

**Evidence**
* `data/mpp.db` (copy): `SELECT MAX(version) FROM schema_migrations` → **4**;
  tables `customers` / `credit_transactions` do not exist; `deliveries` has no
  `error_class`.
* `mpp/database/migrations.py:15` `SCHEMA_VERSION = 6`; migrations 5, 6 and 7
  defined at lines 52–75.
* `mpp/database/models.py:219,244` map `error_class`; `Customer` at line 308.

**Why it matters** Any code path that reads `Delivery`/`Customer` **before**
`Database.init()` runs will raise `OperationalError: no such column` /
`no such table`. All normal entry points construct `App`, which migrates first,
so the product works after one start — but:
* a long-running old process keeps the old schema while a new process may try
  to migrate (SQLite lock contention),
* a migration failure aborts startup,
* anyone opening the DB directly (scripts, external tools) sees an inconsistent
  schema.

**Recommended fix** Apply the pending migrations deliberately: take an
encrypted backup, run `python -m mpp doctor` (constructs `App` → migrates) or
add an explicit `mpp migrate` command, then verify version 7 and that
`customers`/`credit_transactions`/`error_class` exist. Add a schema-version
check to `doctor` output.

**Verification** `PRAGMA table_info(deliveries)` contains `error_class`;
`schema_migrations` max = 6; `PRAGMA quick_check` = ok; tests still green.

---

## B-02 · HIGH · Repository is configured for real publishing

**Evidence** `config/settings.toml`: `[app] mock_mode = false`,
`[telegram] bot_enabled = true`, `admin_ids` has 2 entries, empty token in file;
DB `settings`: `first_run_armed = true`, `global_stop = false`.
Logs show the engine previously polled real Telegram and got TLS errors.

**Why it matters** `python -m mpp run` would attempt real forwards as soon as
Telegram is reachable (5/min), with no VPN isolation
(`require_vpn_isolation = false`) and no proxy. This directly violates the
audit constraint “mock mode only, no real operations”.

**Recommended fix** Do not change silently. Add a startup banner that states
the mode; require an explicit `--live` flag or keep `mock_mode = true` until the
owner deliberately arms. Document the current armed state in the handoff.

**Verification** `mpp status` prints mode and armed state; a test asserts
`_publish_allowed()` is false when `mock_mode=false` and not armed.

---

## B-03 · HIGH · Telethon / MTProto user-account code exists in the project

**Evidence**
* `mpp/platforms/telegram_session.py` (232 lines) — Telethon client, phone/2FA
  login, session file.
* `mpp/platforms/telegram_joiner.py` (302 lines) — join chats as a user.
* `mpp/cli.py:508,568…` — `auth`, `join-links`, `export-invites` subcommands.
* `mpp/config.py:114–119` — `api_id`, `api_hash`, `user_phone`,
  `user_session_path`.
* `config/settings.toml` has those keys (empty/0); `requirements.txt` and
  `pyproject.toml` extras install `telethon`.
* `saas/app/telegram/user_session.py` + `saas` CLI `userbot-login`.

**Why it matters** The project rules forbid Telethon/MTProto/API-ID/phone
login outright. Even though the **publishing path is Bot API only** and these
imports are lazy, the surface exists, adds a forbidden dependency, and can be
triggered by an operator or a future agent.

**Recommended fix** Decide with the owner: remove `telegram_session.py`,
`telegram_joiner.py`, the `auth`/`join-links`/`export-invites` commands, the
config fields, the Telethon extra and its tests; or document them as explicitly
out of scope and unreachable. Do not add functionality to them.

**Verification** `grep -ri telethon mpp pyproject.toml requirements.txt`
returns nothing; `mpp --help` has no `auth`/`join-links`.

---

## B-04 · MEDIUM · 120 deliveries are permanently parked in `needs_manager_review`

**Evidence** DB copy: 139 deliveries → 120 `needs_manager_review`, mostly
`BOT_NOT_MEMBER` (115), plus 15 `pending`. No automatic re-check exists; only
`approve_delivery` / `approve_job_deliveries` move them back.

**Why it matters** The queue looks healthy but will never drain by itself;
after the bot is added to a group, an operator must approve each row (or all).
New posts pile more pending rows behind them. Nothing is lost, but the operator
sees “stuck” behaviour and the health panel stays “needs attention”.

**Recommended fix** Add a safe maintenance job that re-checks
`getChatMember` for destinations with `needs_manager_review` caused by
membership errors, and requeues **only** when the bot is now permitted (rate
limited, audited, never for deleted source messages). Requirement: never
auto-retry deleted source or invalid chat.

**Verification** New unit test with a fake adapter: BOT_NOT_MEMBER + later
permitted → pending; still denied → stays review; source deleted → never
requeued.

---

## B-05 · MEDIUM · Customer quota / balance is not enforced before sending

**Evidence** `mpp/customers/service.py:430` charges a credit **after** a
successful delivery (`app._on_delivery_published`). No balance, quota or
customer-status check exists in `DeliveryManager.process`,
`QueueManager`, or `Scheduler` (`grep balance mpp/core` → no results).
`suspend()` only changes a status flag that the send path never reads.

**Why it matters** The “per-customer quota” requirement is only accounting.
A suspended customer or a zero/negative balance still receives forwards; the
ledger goes further negative. This is a product/functional gap, not a crash.

**Recommended fix** Add a pre-send gate: if the destination has a customer and
that customer is `suspended`, or `quota_limit > 0` and
`quota_used >= quota_limit`, or `balance <= 0`, do not send — park the delivery
as `needs_manager_review` with a clear code (e.g. `CUSTOMER_QUOTA_EXHAUSTED`,
`CUSTOMER_SUSPENDED`) and keep it visible. Never charge in that case.

**Verification** Tests: suspended customer → no adapter call, review reason;
quota exhausted → same; balance 0 → same; after top-up/activation → sends and
charges once.

---

## B-06 · MEDIUM · No retention for logs, metrics, audit, inbox, media

**Evidence** `grep cleanup|delete(|retention` in `app.py`/`metrics.py`/
`telegram_updates.py` finds only `temp.cleanup()` (temporary media). Log files
rotate (`RotatingFileHandler`), but DB tables (`metrics` 202 rows already,
`audit_logs`, `telegram_updates`, `messages`, `media_assets`, `delivery_attempts`)
grow forever.

**Why it matters** A 24/7 local app will grow its DB and media folder without
bound; eventual disk exhaustion stops publishing (doctor shows free space but
nothing prunes).

**Recommended fix** Add an audited maintenance task with conservative defaults
(e.g. metrics 90 days, terminal deliveries 180 days, inbox processed 60 days,
unreferenced media files) and a `--dry-run` report. Never delete audit rows
without an explicit policy.

**Verification** Unit test on a temp DB: rows older than cutoff are removed,
recent rows and audit trail entries of the purge are kept.

---

## B-07 · MEDIUM · Secret-handling weaknesses (local, not remote)

**Evidence**
* `config/settings.toml`: `security.allow_plaintext_fallback = true`; the master
  key exists at `data/keys/master.key` (268 bytes).
* `mpp/dashboard.py:729` prints `dashboard token: …` to stdout; the served HTML
  embeds the token (line 644), and POST compares it with `!=` (line 668).
* Log redaction only covers secrets registered at startup
  (`logging_setup.add_secrets`); a token read later is not automatically
  redacted.
* `saas/.env` (1,824 bytes) exists and may contain credentials — not read in
  this audit.
* No bot token was found in `logs/` (checked patterns), and `settings.toml`
  has an empty `bot_token`.

**Why it matters** The dashboard token in terminal scrollback or screenshots is
a local takeover risk for the state-changing API; plaintext fallback weakens
at-rest encryption if DPAPI is unavailable.

**Recommended fix** Print the token only with an explicit flag
(e.g. `--show-token`), or require a user-supplied token via env; use
`secrets.compare_digest`; set `allow_plaintext_fallback = false` on Windows
after verifying DPAPI; keep `saas/.env` out of any archive; expand redaction to
every secret fetched at runtime.

**Verification** Unit test that dashboard POST without token returns 401/403
(already covered) and that the token is not printed by default; `key-status`
still works with fallback disabled.

---

## B-08 · MEDIUM · Desktop GUI does not take the single-instance lock

**Evidence** `mpp/cli.py:1319 cmd_gui` builds `App` but never acquires
`SingleInstance`; only `cmd_run` (line 82) does. `DesktopApp` runs `refresh()`
every 5 s calling `app.status()` on the Tk thread.

**Why it matters** A GUI and an engine can run simultaneously. SQLite serializes
writes but a long GUI query can hold a read transaction; combined with the
engine’s migrations/backups this can produce `database is locked` after 10 s.
Two GUIs can also open simultaneously.

**Recommended fix** Acquire a separate GUI mutex (or a shared read-mostly
lock), and/or run status queries in a worker thread. Do not block the Tk loop.

**Verification** Start two GUIs → second refuses politely; engine + GUI run
without lock errors in a stress test.

---

## B-09 · MEDIUM · Windows autostart/backup tasks are not registered

**Evidence** `scripts/windows/register_tasks.ps1` defines
`MultiPlatformPublisher-Engine` (AtLogOn) and `-DailyBackup` (09:30), but
`schtasks /Query` reports “The system cannot find the file specified” for both.

**Why it matters** Documented 24/7 operation and nightly backups do not happen;
the app only runs when started manually.

**Recommended fix** Run the registration script **with the owner present**
(`-WhatIf` first), verify with `Get-ScheduledTask`, and document the exact
user/context (the task must run as the user who owns `master.key`).

**Verification** `Get-ScheduledTask -TaskName 'MultiPlatformPublisher-*'`
returns both tasks in Ready state; a manual `Start-ScheduledTask` runs the
engine without a wrong-user key error.

---

## B-10 · LOW · Stale or dead artifacts increase handoff risk

**Evidence**
* `MultiPlatformPublisher-v3.0.0-final.zip` (2026-11-24) predates hardening,
  customers and desktop UI.
* `groups.html` (75 KB, 2026-11-26) is not referenced by code.
* `mpp/admin/local.py`, `mpp/admin/local_manager.py` have **no imports** (dead).
* `platforms/bale.py` and `platforms/bale_rubika.py` duplicate the same client.
* `README.md` claims 47 CLI commands; the CLI has 62.

**Why it matters** A next agent may trust stale docs/zip or edit dead modules.

**Recommended fix** Move the zip/groups.html to an `archive/` folder (do not
delete), delete or wire the dead modules, update README counts.

**Verification** `grep -rn "admin.local" mpp tests` → nothing; README numbers
match `mpp --help`.

---

## B-11 · LOW · `saas/` sub-project contradicts the project constraints

**Evidence** `saas/pyproject.toml` (name `tads` 0.1.0) + FastAPI, PostgreSQL,
Docker Compose, Alembic, `httpx`, Telethon `user_session.py`, a web panel, and
`saas/.env`. Its tests need a live Postgres and were **not run**.

**Why it matters** The repository contains a cloud/SaaS codebase with a
personal-session path while the stated project is local, Bot-API-only, no web
admin, no Telethon. It also doubles the surface a next agent may touch.

**Recommended fix** Decide with the owner whether `saas/` is archived or kept;
if kept, isolate it from the Windows app (it already is) and document it.

**Verification** No `mpp` module imports `saas` or vice versa.

---

## B-12 · LOW · Live rate-limit wait can block `run_once` for up to an hour

**Evidence** `core/scheduler.py:122 _wait_for_rate_limit` sleeps
`delay_seconds()`; `RateLimiter` caps the penalty at 3,600 s
(`MAX_PENALTY_SECONDS`). `run_once` (used by demo/tests/CLI helpers) calls the
same path.

**Why it matters** After a FloodWait in live mode, a demo/simulation command
appears to hang rather than reporting “pacing penalty active”.

**Recommended fix** Bound the wait in non-engine callers, or expose
`RateLimiter.status()` before sleeping and log the remaining penalty; add a
`--no-pacing` flag for mock tools only (never for `run`).

**Verification** Test with a 3,600 s penalty: `run_forever` waits, `run_once`
returns a clear “paused by pacing” result within 1 s.

---

## B-13 · INFO · Test coverage is mock-level by design

`tests/` has 40 files / 244 passing tests, but no real Telegram call, no real
backup restore on live data, no interactive Tk assertions beyond smoke checks,
and no Windows Task Scheduler test. Treat “verified” as “verified offline”.

---

## B-14 · INFO · `forward_fallback = copy` is an attribution risk

**Evidence** `telegram.forward_fallback` (`settings.toml`) and
`forward_mode` control whether content is forwarded with attribution or
re-posted as a copy. The current values were masked during the audit
(`<set:6>` / `<set:7>`); the code path exists (`delivery_manager.process`).
A `copy` fallback silently removes “Forwarded from …”.

**Recommendation** Confirm the intended policy with the owner; log an audit row
when the copy fallback is used.

---

## B-15 · INFO · No version control

`git rev-parse` fails: there is no repository, no diff, no history. Every
change is irreversible except through encrypted backups. A next agent must
snapshot files before edits and must not assume a clean tree.

---

## B-16 · INFO · `SourceGap` heuristics

Gap detection compares numeric message ids and ignores gaps > 1,000
(`content_engine._detect_gap`). Non-numeric ids are skipped. This is documented
behaviour, not a bug; large gaps will not be reported.

---

## Checks that found **no** problem

* No duplicate `(job, destination, operation)` deliveries, no orphan rows, no
  FK violations, `quick_check = ok`.
* No bot token in `logs/` or `config/settings.toml` (empty there).
* Dashboard binds `127.0.0.1` by default; POST endpoints require the token
  (verified by `tests/test_metrics_gaps_dashboard.py`).
* Rate limiter/queue idempotency/permanent-error tests all pass.
