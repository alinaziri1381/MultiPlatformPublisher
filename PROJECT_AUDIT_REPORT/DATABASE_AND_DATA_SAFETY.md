# DATABASE AND DATA SAFETY

## 1. Engine and files

| Item | Value |
|---|---|
| Engine | SQLite 3 (stdlib), SQLAlchemy 2 ORM |
| File | `data/mpp.db` (401,408 bytes at audit time) |
| Journal | WAL (`data/mpp.db-wal`), `synchronous=NORMAL`, `busy_timeout=10000`, `foreign_keys=ON` |
| Integrity | `PRAGMA quick_check` → `ok`; `foreign_key_check` → no violations |
| Migrations | Custom registry in `mpp/database/migrations.py` (not Alembic) |
| Code schema version | **6** (`SCHEMA_VERSION = 6`) |
| Live schema version | **4** (`schema_migrations`: 1 initial, 2 account_flood_until, 3 source_collector_account, 4 telegram_updates_inbox) |
| Backup dir | `data/backups/` — 2 AES-256-GCM `.enc` files; pre-migration copies as `pre-migration-*.db` |

## 2. Tables actually present in the live DB (26)

`account_rate_limits, accounts, audit_logs, backups, bots, contact_sources,
contacts, deliveries, delivery_attempts, destinations, formatter_rules,
link_memberships, links, media_assets, message_media, messages, metrics,
platform_connections, publication_jobs, publication_runs, schema_migrations,
settings, source_checkpoints, source_gaps, sources, telegram_updates`

**Missing vs. the code (models create them on next start):**
`customers`, `credit_transactions` — so the customer/credit feature is not yet
usable on this database. `deliveries` and `delivery_attempts` also lack the
`error_class` column added in migration v5.

This is an unavoidable consequence of the code being newer than the database;
it is listed as finding **B-01**.

## 3. Model reference (`mpp/database/models.py`, 29 classes / 28 tables)

| Group | Tables | Notes |
|---|---|---|
| Schema | `schema_migrations` | version/name/applied_at |
| Sources | `sources`, `source_checkpoints`, `source_gaps` | unique `(platform, external_id)`; checkpoint per source |
| Content | `messages`, `message_media`, `media_assets` | unique `(source_id, source_message_id)`; SHA-256 unique |
| Accounts | `accounts`, `bots`, `platform_connections`, `account_rate_limits` | tokens encrypted in `bots.token_ciphertext`; `flood_until` |
| Topology | `destinations` | unique `(platform, external_id)`; `assigned_account_id`; `customer_id` (v6); accepted source ids JSON; blocked-title logic is in routing |
| Queue | `publication_runs`, `publication_jobs`, `deliveries`, `delivery_attempts` | job status/expiry; unique `(job, destination, operation)`; attempts keep full history |
| Inbox | `telegram_updates` | unique `update_id`; album id; status/reason |
| Customers | `customers`, `credit_transactions` | unique `code`; unique `delivery_id` per debit (idempotent charge) |
| Ops | `settings`, `audit_logs`, `backups`, `metrics`, `contacts`, `contact_sources`, `links`, `link_memberships`, `formatter_rules` | key/value state, append-only metrics |

Key relationships (FKs are declared and enforced):

```
sources 1─n messages 1─n message_media n─1 media_assets
messages 1─n publication_jobs 1─n deliveries n─1 destinations n─1 accounts
deliveries 1─n delivery_attempts
customers 1─n credit_transactions n─1 deliveries (nullable, SET NULL)
customers.notify_destination_id ─ destinations (SET NULL)
telegram_updates.source_id ─ sources (nullable)
```

## 4. Indexes

Live DB has 39 non-trivial indexes (all FK columns, `deliveries.status`,
`jobs.status/created`, `telegram_updates.status/update_id/media_group_id`,
`metrics.name/created_at`, `audit_logs.action`, etc.).
Code/migration v5 adds two covering indexes that are **not yet applied**:

* `ix_deliveries_status_not_before (status, not_before)` — the claim/expiry path;
* `ix_jobs_message_status (message_id, status)` — the idempotent enqueue lookup.

## 5. Data snapshot (read-only copy)

| Table | Rows | Comment |
|---|---|---|
| accounts | 4 | mock account + `manager-bot` + `bot2` (enabled) + duplicate `bot2` (disabled) |
| destinations | 117 | 115 enabled Telegram + 1 disabled + 1 mock |
| sources | 3 | mock source, `@Faraz_car` (disabled), `-1002201010057` (permitted) |
| deliveries | 139 | 120 review, 15 pending, 4 published |
| delivery_attempts | 4 | only real attempts are recorded (permission failures are not attempts) |
| publication_jobs | 6 | 4 completed, 2 partial |
| telegram_updates | 3 | all enqueued with 📞 |
| audit_logs | 31 | approve_delivery etc. |
| metrics | 202 | bot_updates_received 80, bot_poll_failures 55, … |
| backups | 2 | metadata rows for the encrypted files |
| customers / credit_transactions | absent | schema v4 |
| media_assets / messages | 0 / 6 | collected posts have no stored media (forward path uses Telegram’s own media) |

Integrity checks performed on the copy: no duplicate delivery rows
(`job_id, destination_id, operation_type`), no orphan deliveries/jobs/
destinations, no attempts without a delivery, no FK violations.

## 6. Migration history and safety

| Version | Name | Applied live |
|---|---|---|
| 1 | initial | yes |
| 2 | account_flood_until | yes |
| 3 | source_collector_account | yes |
| 4 | telegram_updates_inbox | yes |
| 5 | error_classification_and_queue_indexes | **no** |
| 6 | customer_credit_accounts | **no** |

`Database.init()` now:
1. computes pending versions (read-only),
2. copies the SQLite file with the SQLite backup API to
   `data/backups/pre-migration-YYYYMMDD-HHMMSS.db` when migrations are pending,
3. runs `create_all` + pending migrations inside one transaction each,
4. fails loudly if the backup cannot be created.

Migrations are additive and guarded (`_has_table`, `_columns` checks), so they
are safe to re-run. No migration deletes or rewrites existing rows.

## 7. Queue durability and transaction behaviour

* Enqueue and claim are single transactions; the claim is one
  `UPDATE … WHERE id = (SELECT …) RETURNING id` — atomic under SQLite.
* `not_before` implements backoff; `expires_at` is NULL by default (jobs never
  silently expire).
* `deliveries` carries the authoritative status; `publication_jobs.status` is a
  derived summary refreshed after terminal transitions.
* Startup recovery converts `publishing` → `unknown_result`; the maintenance
  loop reaps claims older than `claim_lease_seconds` the same way.
* Credit debit is guarded by `UNIQUE (delivery_id)` in `credit_transactions`,
  so a repeated hook cannot double-charge (once the customer tables exist).

## 8. Backup and restore

* Create: `encrypted(stdout)`: SQLite online backup → dump → AES-256-GCM,
  stored as `data/backups/mpp-<ts>-<kind>.enc` + a `backups` DB row + metric.
* Retention: daily/weekly limits from `[backup]`.
* Restore: decrypt to temp, `sqlite3.backup()` into the live file (Windows-safe,
  no unlink), then boot with `GLOBAL_STOP` and mark pending deliveries
  `needs_manager_review` (`RESTORE_REVIEW`).
* A pre-restore safety backup is attempted before replacing the DB.
* Never exercised on the real database during this audit.

## 9. Data-safety risks

| Risk | Severity | Detail |
|---|---|---|
| Schema lag (v4 vs v7) | HIGH | Until a process runs `Database.init()`, code that reads `Delivery.error_class` / `Customer` fails (`no such column` / `no such table`). Normal CLI/GUI startup migrates first. |
| No version control | HIGH | No git history; no way to diff or revert. Backups are the only rollback. |
| Live publishing armed | HIGH | Not a DB risk but affects data: real sends would write real state. |
| No retention policy | MEDIUM | `metrics`, `audit_logs`, `telegram_updates`, `messages`, `media_assets` grow forever. |
| Single-writer assumption | MEDIUM | WAL allows readers, but two writers (GUI + old engine) can produce `database is locked` after the 10 s timeout. |
| Two bot accounts named `bot2` | LOW | One disabled; identity relies on `admin_bot_account_id`/label. |
| Sensitive local files | MEDIUM | `data/keys/master.key`, `config/settings.toml`, `data/backups`, `saas/.env` are outside version control (no repo) but not encrypted at rest except bot tokens. |

## 10. Recommendations (do not execute without owner approval)

1. Run one command that constructs `App` (e.g. `python -m mpp doctor`) to apply
   v5/v6/v7 **after** confirming the pre-migration backup exists.
2. Add a read-only `mpp db-check` (quick_check, schema version, duplicate
   detection) and include it in `doctor`.
3. Add retention with conservative defaults and an audit row per purge.
4. Take a fresh encrypted backup before any code change to the schema.
