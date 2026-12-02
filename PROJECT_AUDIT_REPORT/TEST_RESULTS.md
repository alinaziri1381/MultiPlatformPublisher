# TEST RESULTS

All commands were run on the owner’s Windows machine from the project root
(`E:\Work\فوروارد تلگرام`) using the project virtualenv. No real Telegram
request was made; no file, backup or database was modified except:
read-only copying of `data/mpp.db` to a temp folder, and pytest’s own temp
databases.

## 1. Commands and results

| # | Command | Result |
|---|---|---|
| 1 | `git rev-parse --show-toplevel` | `fatal: not a git repository` (no repo) |
| 2 | `.venv/Scripts/python.exe --version` | Python 3.12.10 |
| 3 | `.venv/Scripts/python.exe -m pytest --tb=no` | **244 passed, 0 failed**, ~32.56 s, exit 0 |
| 4 | `.venv/Scripts/python.exe -m pytest -q -x` (earlier, after fixes) | exit 0, all dots |
| 5 | `.venv/Scripts/python.exe -m pytest tests/test_engine_hardening.py -q` | 22 passed, exit 0 |
| 6 | `.venv/Scripts/python.exe -m mpp --help` | exit 0 (62 subcommands listed) |
| 7 | SQLite copy + `PRAGMA quick_check` | `ok` |
| 8 | SQLite copy + `PRAGMA foreign_key_check` | no violations |
| 9 | SQLite copy table/count/index/migration queries | 26 tables, 39 indexes, schema v4 |
| 10 | Duplicate/orphan queries on the copy | 0 duplicates, 0 orphans, 0 dangling attempts |
| 11 | `schtasks /Query /TN MultiPlatformPublisher-Engine` | “The system cannot find the file specified” |
| 12 | `schtasks /Query /TN MultiPlatformPublisher-DailyBackup` | same (not registered) |
| 13 | Masked read of `config/settings.toml` (no secret values printed) | `mock_mode=false`, `bot_enabled=true`, 2 admin ids, empty token, VPN isolation off |
| 14 | Read-only scan of `settings` table keys | `first_run_armed=true`, `global_stop=false`, last poll error `SSL: UNEXPECTED_EOF_WHILE_READING` |
| 15 | `grep` scans for Telegram API method names, Telethon, proxies, urllib | inventory built (see API_INVENTORY.md) |
| 16 | `grep` scan of `logs/` for token patterns | no bot token or dashboard token found |

Earlier in the same session, before the concurrent customer/desktop work was
finalised, the suite briefly reported collection errors for
`tests/test_customers_credit.py` and one failing desktop test; those files were
completed by the parallel work and the final run above is fully green.
This variability is a hint that the working tree was being edited during the
audit (no VCS to show a diff).

## 2. Automated test inventory (40 files)

Engine: `test_queue`, `test_delivery`, `test_scheduler`, `test_state_machine`,
`test_engine_hardening`, `test_chaos`, `test_load`, `test_forward_path`,
`test_telegram_album`, `test_content_routing`, `test_routing_limit`,
`test_formatter`, `test_media`, `test_app_e2e`.
Collectors/admin: `test_bot_collector`, `test_source_access`,
`test_membership_log`, `test_admin_bot`, `test_cli`, `test_first_run_gate`.
Security: `test_crypto`, `test_redaction`, `test_key_escrow`,
`test_single_instance`, `test_proxy`, `test_platforms`.
Data/ops: `test_links_contacts`, `test_metrics_gaps_dashboard`,
`test_metrics_persian`, `test_review_rows_persian`, `test_group_health`,
`test_customers_credit`, `test_desktop_ui`, `test_desktop_viewmodels`,
`test_join_governor_and_multiaccount`, `test_phase5_scenarios`,
`test_join_links`, `test_telegram_session`.

## 3. What was NOT tested (and why)

| Area | Reason |
|---|---|
| Any real Telegram Bot API call (getUpdates, forward, send) | Forbidden by the audit rules; would publish real content |
| Live collection from the source channel | Same; plus Telegram is currently unreachable (TLS EOF) |
| Admin bot menu against Telegram | Needs a live token and the owner’s account |
| Encrypted restore on the real database | Destructive; only unit-level restore helpers were read |
| Windows Task Scheduler start | Tasks are not registered; registering changes OS state |
| Desktop UI interaction by hand | No display-driven test allowed; only headless smoke tests ran |
| `saas/` test suite | Requires PostgreSQL (`docker compose`), not installed/running; separate sub-project |
| Bale/Rubika live adapters | Disabled in config; no credentials |
| Backup retention / pruning | Not implemented |
| Long-running 24/7 behaviour, memory growth | Out of scope for a single audit run |

## 4. Reproduce the audit

```bash
# 1. environment
.venv/Scripts/python.exe --version

# 2. suite (mock-only, safe)
.venv/Scripts/python.exe -m pytest --tb=no

# 3. CLI surface
.venv/Scripts/python.exe -m mpp --help

# 4. database inspection on a COPY (never the live file)
#    copy data/mpp.db (+ -wal/-shm) to a temp dir, then:
#    PRAGMA quick_check; PRAGMA foreign_key_check;
#    SELECT MAX(version) FROM schema_migrations;
#    SELECT status, COUNT(*) FROM deliveries GROUP BY status;

# 5. mode check without printing secrets
#    read config/settings.toml and print only keys/emptiness + booleans
```

## 5. Conclusion

The offline suite is green and the database copy is structurally healthy.
That proves the engine logic and migrations under mock conditions — it does
**not** prove live Telegram behaviour, live quota enforcement, restore safety,
or Windows autostart. Those remain unverified and are listed in
`REMAINING_WORK.md`.
