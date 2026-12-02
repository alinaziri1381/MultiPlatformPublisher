# FEATURE_INVENTORY

Status vocabulary: **IMPLEMENTED AND VERIFIED** (code path + automated test
exercised it), **IMPLEMENTED BUT NOT VERIFIED** (code exists, tests are
indirect or absent; live behaviour unknown), **PARTIALLY IMPLEMENTED**,
**NOT IMPLEMENTED**, **BROKEN**, **UNKNOWN**.

“Verified” here means verified by the local pytest suite or by direct DB/code
inspection — never by a real Telegram call. No real message was sent.

## Forwarding engine

| Feature | Status | Evidence / files | Gaps |
|---|---|---|---|
| Bot API update collection (`getUpdates`, long poll, offset persisted before use) | IMPLEMENTED AND VERIFIED | `collectors/telegram_updates.py`; `tests/test_bot_collector.py` | Requires reachable Telegram; live last poll failed with TLS EOF |
| Durable update inbox (`telegram_updates`, unique `update_id`) | IMPLEMENTED AND VERIFIED | `source_collector.record_update`; collector tests | Old rows never pruned |
| Source matching (`@username`, numeric, `-100` prefix) | IMPLEMENTED AND VERIFIED | `_match_source`, `_source_variants`; collector tests | Chat id changes are not followed |
| 📞 filter on text **and** caption | IMPLEMENTED AND VERIFIED | `PHONE_EMOJI` check; collector tests | Fixed marker (not configurable) |
| Album grouping by `media_group_id` + debounce | IMPLEMENTED AND VERIFIED | `process_pending`, `_enqueue_group`; `test_telegram_album.py` | Album part arriving later than debounce becomes a separate post |
| Media group forward (`forwardMessages`, partial detection) | IMPLEMENTED AND VERIFIED | `telegram_bot.forward`, `FORWARD_PARTIAL`; `test_telegram_album.py`, `test_forward_path.py` | — |
| Ingest dedup `(source, message_id)` | IMPLEMENTED AND VERIFIED | unique constraint + `IngestResult.created` | — |
| Media SHA-256 dedup | IMPLEMENTED AND VERIFIED | `media/storage.py`; `test_media.py` | Files never garbage-collected |
| Routing (enabled destinations, accepted sources, blocked keywords) | IMPLEMENTED AND VERIFIED | `routing_engine.py`; `test_content_routing.py` | Keyword list is a blunt title match |
| Per-post destination limit + rotation cursor | IMPLEMENTED AND VERIFIED | `_apply_limit`; `test_routing_limit.py` | Cursor is global, not per source |
| Persistent queue with per-destination rows | IMPLEMENTED AND VERIFIED | `queue_manager.py`; `test_queue.py` | — |
| Idempotent enqueue (one active job per message) | IMPLEMENTED AND VERIFIED | `QueueManager.enqueue`; `test_engine_hardening.py` | — |
| Serial sending (one in flight) | IMPLEMENTED AND VERIFIED | `scheduler.run_tick`; `test_scheduler.py` | — |
| Conservative pacing (5/min default, hard clamp, persisted last-send) | IMPLEMENTED AND VERIFIED | `rate_limiter.py`; unit + live-mode integration test | Only per process; two processes are prevented by mutex, not by the limiter |
| Adaptive slowdown on FloodWait / timeouts | IMPLEMENTED AND VERIFIED | `RateLimiter.record`; hardening tests | Decay is generous (5 successes) |
| FloodWait account pause (`retry_after`) | IMPLEMENTED AND VERIFIED | `pause_account`; `test_delivery.py`, `test_chaos.py` | — |
| Permanent vs temporary error taxonomy, no retry on permanent | IMPLEMENTED AND VERIFIED | `error_policy.py`; hardening tests | Some codes are heuristic |
| Deleted source message → terminal `failed` | IMPLEMENTED AND VERIFIED | `telegram_error`, `_error_result`; `test_platforms.py` | Regex on Telegram descriptions |
| Bot removed / not a member / blocked → review, no retry | IMPLEMENTED AND VERIFIED | `BOT_REMOVED`, `BOT_NOT_MEMBER`; live DB has 115 such rows | No automatic re-check loop |
| Permission cache (`getChatMember`, 1 h) | IMPLEMENTED AND VERIFIED | `DeliveryManager._permission_for` | Stale for up to an hour |
| Ambiguous outcome → `unknown_result`, manual resolution | IMPLEMENTED AND VERIFIED | `state_manager.recover`, `resolve_unknown_delivery`; `test_state_machine.py` | Human work by design |
| Crash-safe queue recovery (lease reaping) | IMPLEMENTED AND VERIFIED | `reap_stale_claims`; `test_queue.py` | Lease defaults to 10 min |
| One destination failing does not stop others | IMPLEMENTED AND VERIFIED | per-delivery rows; `test_chaos.py`, `test_load.py` | — |
| Emergency global stop | IMPLEMENTED AND VERIFIED | `StateManager.GLOBAL_STOP_KEY`; `test_state_machine.py` | — |
| Forwarding pause (queue preserved) | IMPLEMENTED BUT NOT VERIFIED | `_publish_allowed`, `pause_forwarding`; wired into scheduler gate | No dedicated test found |
| Kill switch (VPN route probe) | IMPLEMENTED BUT NOT VERIFIED | `network/vpn.py`, `telegram_dc_validator` | Disabled in current config (`require_vpn_isolation=false`); never exercised live |
| Formatter contract (no silent truncation, resize, album limits) | IMPLEMENTED AND VERIFIED | `core/formatter.py`, `_try_fix`; `test_formatter.py` | — |

## Collection, accounts and topology

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Single manager-bot identity resolution | IMPLEMENTED AND VERIFIED | `_resolve_admin_bot_token`; `test_bot_collector.py` | Requires token + `admin_bot_account_id` |
| Multiple bot accounts / panel pollers | IMPLEMENTED BUT NOT VERIFIED | `_build_panel_pollers`; DB has 3 bot accounts | Same token twice would conflict; guarded |
| Destination import from Telegram Desktop JSON | IMPLEMENTED BUT NOT VERIFIED | `import-destinations`, `list-export` CLI | Format drift; not exercised in audit |
| Source/destination access checks | IMPLEMENTED AND VERIFIED | `check-access`; `test_source_access.py` | Needs network for real verdicts |
| Auto-assign destination on `my_chat_member` | IMPLEMENTED AND VERIFIED | `_assign_destination`; `test_membership_log.py` | — |
| Join links with a user account (Telethon) | IMPLEMENTED BUT VIOLATES CONSTRAINTS | `platforms/telegram_joiner.py`, CLI `join-links`/`auth` | Must not be used/expanded per project rules |
| Join governor (1 join / 20 min, confirmation) | IMPLEMENTED AND VERIFIED (mock) | `collectors/join_governor.py`; `test_join_governor_and_multiaccount.py` | Tied to the forbidden Telethon path |

## Owner tooling

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| CLI (62 subcommands) | IMPLEMENTED AND VERIFIED | `cli.py`; `test_cli.py`; `--help` exits 0 | Some commands need live credentials |
| Localhost dashboard + token POST API | IMPLEMENTED AND VERIFIED | `dashboard.py`; `test_metrics_gaps_dashboard.py` | Token printed to stdout; GET page embeds token |
| Tkinter desktop control room (5 pages) | IMPLEMENTED AND VERIFIED (smoke) | `admin/desktop.py`; `test_desktop_ui.py` | No single-instance lock; UI calls DB on Tk thread |
| Persian admin bot menu (buttons, review, emergency) | IMPLEMENTED AND VERIFIED (mock adapter) | `admin/bot.py`; `test_admin_bot.py` | Needs live bot; last live sends failed |
| Group health dashboard / error feed / reactivate | IMPLEMENTED AND VERIFIED | `monitoring/health.py`; `test_group_health.py` | Reactivation is manual |
| Customers, credits, quota fields, ledger | IMPLEMENTED AND VERIFIED | `customers/service.py`; `test_customers_credit.py` | **Quota/balance is not enforced before sending** (see B-12) |
| Remaining-credit notice queue | IMPLEMENTED BUT NOT VERIFIED | `pending_notices`, `flush_credit_notices` | Requires live admin bot + notify destination; not tested |
| Encrypted backup + retention | IMPLEMENTED AND VERIFIED (create) | `backup/manager.py`; `test_crypto.py` | 2 files exist; auto-backup runs in maintenance |
| Restore with forced `GLOBAL_STOP` | IMPLEMENTED BUT NOT VERIFIED | `restore_backup` in `app.py` | Never executed on real data |
| Audit log | IMPLEMENTED AND VERIFIED | `AuditLog`, `state.audit`; `test_cli.py`/dashboard tests | No retention |
| Prometheus text export | IMPLEMENTED AND VERIFIED | `Metrics.prometheus`; dashboard test | Local only |
| Offline HTML executive report | IMPLEMENTED BUT NOT VERIFIED | `export_executive_report` | No test asserted output content |
| Contacts + safe CSV/Excel export | IMPLEMENTED AND VERIFIED | `contacts/manager.py`; `test_links_contacts.py` | Manual data only |

## Platform adapters and infrastructure

| Feature | Status | Evidence | Gaps |
|---|---|---|---|
| Mock adapter (latency, FloodWait, failures, albums) | IMPLEMENTED AND VERIFIED | `platforms/mock.py`; whole suite | — |
| Telegram Bot API adapter (JSON + multipart, SOCKS5 proxy) | IMPLEMENTED AND VERIFIED (unit) | `telegram_bot.py`, `proxy.py`; `test_platforms.py`, `test_proxy.py` | Never verified against live Telegram |
| Bale adapter (bot API) | IMPLEMENTED BUT NOT VERIFIED | `platforms/bale.py`; disabled | No live test |
| Rubika adapter (v3) | IMPLEMENTED BUT NOT VERIFIED | `platforms/rubika.py`; disabled | No live test |
| Instagram | NOT IMPLEMENTED (blocked by policy) | `platforms/instagram.py` | Deliberate |
| Versioned migrations + pre-migration backup | IMPLEMENTED AND VERIFIED | `database/migrations.py`, `connection.py`; hardening tests | Live DB still at v4 (see B-01) |
| Windows install / Task Scheduler scripts | IMPLEMENTED BUT NOT VERIFIED | `scripts/windows/*.ps1`; tests read the script text | Tasks are **not registered** on this machine |
| Windows single-instance engine guard | IMPLEMENTED AND VERIFIED | `SingleInstance` named mutex; `test_single_instance.py` | GUI does not take the lock |
| Log redaction of secrets | IMPLEMENTED AND VERIFIED | `logging_setup.py`; `test_redaction.py` | Only registered secrets are redacted |

## Separate sub-project

| Feature | Status | Evidence | Notes |
|---|---|---|---|
| `saas/` FastAPI + PostgreSQL + Docker + Telethon read-only session | IMPLEMENTED (separate, untested here) | `saas/README.md`, `saas/app/**`, `saas/tests/**` | Outside the Windows forwarder; violates “no SaaS / no Telethon” constraints if used |
| `MultiPlatformPublisher-v3.0.0-final.zip` | STALE ARTIFACT | root file, 2026-11-24 | Predates hardening, customers, desktop UI |
| `groups.html` | UNKNOWN / manual artifact | root file, 75 KB | Not referenced by code |
| `mpp/admin/local.py`, `local_manager.py` | DEAD CODE | no imports found | Candidate for removal |
