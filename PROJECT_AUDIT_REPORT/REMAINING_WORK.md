# REMAINING WORK — PRIORITIZED BACKLOG

Rules for all tasks: keep Bot-API-only publishing, never reset the database,
back up before migrations, add tests, report modified files. Tasks marked
**[parallel-safe]** touch disjoint files and can be assigned to separate agents.

## P0 — Release blockers / safety

### T-01 · Apply pending DB migrations (v4 → v7) and verify
* **Priority** P0 · **Complexity** Small · **Parallel-safe** No (DB)
* **Files** none (run), `mpp/database/migrations.py`, `mpp/database/connection.py`
* **Change** Take an encrypted backup; run a command that constructs `App`
  (`python -m mpp doctor`) so `Database.init()` applies v5/v6/v7; verify schema
  version 7, `error_class` columns, `customers`, `credit_transactions`, new
  indexes. Add the schema version + `quick_check` result to `doctor` output.
* **Acceptance** `schema_migrations` max = 6; `quick_check = ok`; all 244 tests
  still pass; `data/backups/pre-migration-*.db` exists.
* **Tests** New test: initialize twice, columns/indexes present (already in
  `tests/test_engine_hardening.py`), plus a `doctor` assertion.
* **Risk** Migration runs against the live DB; require owner present and a fresh
  encrypted backup first.

### T-02 · Make live mode explicit and hard to trigger by accident
* **Priority** P0 · **Complexity** Small · **Parallel-safe** No (App/CLI)
* **Files** `mpp/cli.py` (`cmd_run`), `mpp/app.py`, `config/settings.example.toml`
* **Change** Print a prominent mode/armed banner on start; require an explicit
  confirmation (e.g. `--live` or `arm` + typed confirmation) before real sends;
  never change the owner’s current config yourself.
* **Acceptance** Starting with `mock_mode=false` and not armed performs zero
  sends; the banner states mode, armed, VPN, proxy.
* **Tests** `test_first_run_gate.py` extension: unarmed live app sends nothing.
* **Risk** Behaviour change for the owner’s current armed setup — coordinate.

### T-03 · Remove the Telethon/MTProto surface (owner decision)
* **Priority** P0 (policy) · **Complexity** Medium · **Parallel-safe** No
* **Files** `mpp/platforms/telegram_session.py`, `telegram_joiner.py`,
  `mpp/cli.py` (`auth`, `join-links`, `export-invites`), `mpp/config.py`,
  `pyproject.toml`, `requirements.txt`, `tests/test_telegram_session.py`,
  `tests/test_join_links.py`
* **Change** Delete/disable the user-account path, remove `api_id`/`api_hash`/
  `user_phone`/session config and the Telethon extra; keep the Bot API joiner
  alternative (bot must be added by an admin).
* **Acceptance** `grep -ri telethon mpp pyproject.toml requirements.txt` is
  empty; `mpp --help` has no user-login commands; suite green.
* **Tests** Remove the Telethon tests; add a test that no forbidden module is
  importable from `mpp` at startup.
* **Risk** Drops a documented (but forbidden) feature; confirm with owner.

### T-04 · Put the project under version control
* **Priority** P0 (handoff) · **Complexity** Small · **Parallel-safe** Yes
* **Files** `.gitignore` (already covers data/config), new git repo
* **Change** `git init`, commit the current state on a branch, never commit
  `data/`, `config/settings.toml`, `backups`, `.env`, `saas/.env`.
* **Acceptance** `git status` clean apart from ignored files; history has one
  baseline commit; secrets not present (`git grep -i token` on tracked files).
* **Risk** None if `.gitignore` is respected.

## P1 — Essential reliability / correctness

### T-05 · Enforce customer balance/quota/status before sending
* **Priority** P1 · **Complexity** Medium · **Parallel-safe** Yes (delivery)
* **Files** `mpp/core/delivery_manager.py`, `mpp/customers/service.py`,
  `mpp/app.py`, `mpp/core/error_policy.py` (new codes)
* **Change** Pre-send gate for destinations linked to a customer: suspended,
  zero/negative balance, or exhausted per-period quota → `needs_manager_review`
  with `CUSTOMER_SUSPENDED` / `CUSTOMER_QUOTA_EXHAUSTED` / `CUSTOMER_NO_BALANCE`;
  no adapter call, no charge. Keep accounting exactly-once.
* **Acceptance** No send for blocked customers; after top-up/activation the
  delivery sends once and charges once.
* **Tests** Unit tests with mock adapter + temp DB covering all three blocks and
  the unblock path.
* **Risk** Could stop an active business flow if configured wrong; make the gate
  opt-in per destination/customer with a documented default.

### T-06 · Safe re-check and requeue for membership/permission errors
* **Priority** P1 · **Complexity** Medium · **Parallel-safe** Yes (queue/collector)
* **Files** new maintenance function (e.g. `mpp/monitoring/health.py` or
  `mpp/core/recovery.py`), `mpp/app.py` (`_maintenance_loop`), `mpp/cli.py`
* **Change** Periodically re-check `getChatMember` for destinations whose
  review reason is `BOT_NOT_MEMBER`/`BOT_REMOVED`/`PERMISSION_DENIED`; requeue
  only when now permitted, rate-limited and audited; never for deleted source.
* **Acceptance** 115 stuck rows recover after the bot is added; still-denied rows
  stay in review; the operation is visible in `audit_logs`.
* **Tests** Fake adapter: denied → review, then permitted → pending; source
  deleted → never requeued.
* **Risk** Extra API calls; cap per run and reuse the permission cache.

### T-07 · Register Windows autostart/backup tasks (owner action)
* **Priority** P1 · **Complexity** Small · **Parallel-safe** No (OS state)
* **Files** `scripts/windows/register_tasks.ps1`, `INSTALL_WINDOWS.md`
* **Change** Run `-WhatIf`, then register; document the user context and key
  ownership; verify both tasks Ready.
* **Acceptance** `Get-ScheduledTask -TaskName 'MultiPlatformPublisher-*'` shows
  two Ready tasks; a manual start works.
* **Risk** A task under the wrong user cannot decrypt the master key.

### T-08 · Harden secrets handling
* **Priority** P1 · **Complexity** Small · **Parallel-safe** Yes
* **Files** `mpp/dashboard.py`, `mpp/logging_setup.py`, `mpp/security/*`,
  `config/settings.example.toml`
* **Change** Do not print the dashboard token by default (flag/env instead);
  use `secrets.compare_digest`; document/disable `allow_plaintext_fallback` on
  Windows; redact every runtime-decrypted secret.
* **Acceptance** Token absent from stdout by default; timing-safe compare;
  `key-status` still works with DPAPI.
* **Tests** Dashboard auth test extended; redaction test injects a late secret.
* **Risk** Low.

### T-09 · Add data retention with audited defaults
* **Priority** P1 · **Complexity** Medium · **Parallel-safe** Yes
* **Files** new `mpp/maintenance/prune.py`, `mpp/app.py`, `mpp/cli.py`
* **Change** Prune processed `telegram_updates`, old terminal deliveries/
  attempts, old metrics, unreferenced media files; keep audit logs; `--dry-run`.
* **Acceptance** Rows older than the policy are removed; a purge audit row is
  written; recent/active rows untouched.
* **Tests** Temp DB with old/new rows; dry-run changes nothing.
* **Risk** Irreversible deletion — default to disabled and require a flag.

### T-10 · GUI single-instance guard + non-blocking refresh
* **Priority** P1 · **Complexity** Small · **Parallel-safe** Yes (admin)
* **Files** `mpp/cli.py` (`cmd_gui`), `mpp/admin/desktop.py`
* **Change** Take a GUI-scoped mutex; run `app.status()`/health queries off the
  Tk thread (worker + `after`).
* **Acceptance** Second GUI refuses; UI stays responsive during DB work.
* **Tests** Headless test for the guard; existing desktop smoke tests stay green.
* **Risk** Low.

## P2 — Important product completeness

* **T-11** `doctor`/`db-check`: quick_check, schema version, duplicate scan,
  free space, WAL size, rate-limit state, last backup age. Files:
  `mpp/app.py`, `mpp/cli.py`, `mpp/monitoring/health.py`. Small.
* **T-12** Sync docs: README command count (62), architecture, mode warnings;
  archive the stale zip/`groups.html`; delete dead `admin/local*.py`. Small.
* **T-13** Pacing UX: report the remaining penalty instead of silently sleeping
  in `run_once`; `--no-pacing` only for mock tools. Files: `core/scheduler.py`,
  `cli.py`. Small.
* **T-14** Copy-fallback policy: audit row + explicit config warning when
  attribution is dropped. Files: `core/delivery_manager.py`, `config.py`. Small.
* **T-15** Decide the fate of `saas/` (archive or isolate); document. Small.
* **T-16** Per-source routing fairness/cursor keying. Files:
  `core/routing_engine.py`. Medium.
* **T-17** Backup restore drill on a disposable copy + documented runbook.
  Files: `docs/RUNBOOK.md`, script. Medium.

## P3 — Optional / future

* **T-18** Standalone `.exe` packaging (PyInstaller/NSSM) — currently venv only.
* **T-19** Live smoke test checklist for Bale/Rubika behind explicit flags.
* **T-20** Health history charts and alert notifications (local only).
* **T-21** Config validation command (`mpp config-check`) with clear errors.
* **T-22** Structured (JSON) log option with retention.

## Suggested parallel split for multiple agents

* Agent A (DB/CLI): T-01, T-04, T-11.
* Agent B (engine): T-05, T-13, T-16.
* Agent C (maintenance): T-06, T-09, T-17.
* Agent D (UI/security/docs): T-08, T-10, T-12, T-14.

Never run two agents on `mpp/app.py` or `mpp/core/delivery_manager.py` at the
same time. Coordinate T-01 (migration) before anything that reads new columns.
