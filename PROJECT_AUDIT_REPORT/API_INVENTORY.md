# API_INVENTORY

All Telegram traffic uses the **Bot API over HTTPS** (`urllib.request`, optional
SOCKS5/HTTP proxy). No webhook is registered; no inbound port is opened.

## 1. Telegram Bot API methods actually called

| Method | File · function | Purpose | Runtime use | Error handling |
|---|---|---|---|---|
| `getUpdates` | `platforms/telegram_bot.py:get_updates` ← `collectors/telegram_updates.py:poll_once` | long poll for `channel_post`, admin commands, callbacks, `my_chat_member` | **Yes** (manager + panel pollers) | retry every 5 s, failures counted in settings/metrics; 409 triggers `deleteWebhook` |
| `getMe` | `telegram_bot.py:get_me` (lazy, for `_bot_id`) | resolve bot user id for `getChatMember` | Yes (first permission check) | errors surface as `unknown` permission |
| `deleteWebhook` | `telegram_bot.py:delete_webhook` | only on offset-bootstrap 409 (another consumer/webhook exists) | Conditional | warning only |
| `getChatMember` | `telegram_bot.py:_member_status` ← `check_permission`, `check_source_access` | bot membership/admin rights in destination; admin check on source | Yes (cached 1 h) | 400/403/404 → `denied`; other → `unknown` |
| `getChat` | `telegram_bot.py:check_permission` | chat type (channel vs group) to interpret rights | Yes | same as above |
| `forwardMessage` | `telegram_bot.py:forward` | publish one source message with attribution | Yes (primary publish path) | classified (`FLOOD_WAIT`, `FORWARD_SOURCE_DELETED`, `BOT_REMOVED`, …) |
| `forwardMessages` | `telegram_bot.py:forward` | publish an album atomically, preserve grouping | Yes (albums) | partial count → `needs_manager_review` |
| `sendMessage` | `telegram_bot.py:send`, `admin/bot.py:send` | copy path for text; admin notices/panel | Yes (copy path + admin bot) | classified |
| `sendPhoto` | `telegram_bot.py:send` | copy path, image media | Yes (copy fallback only) | classified |
| `sendDocument` | `telegram_bot.py:send` | copy path, non-image media | Yes (copy fallback only) | classified |
| `sendMediaGroup` | `telegram_bot.py:_send_media_group` | copy path, multi-photo albums (≤10) | Yes (copy fallback only) | classified |
| `answerCallbackQuery` | `admin/bot.py:_answer` | acknowledge inline-keyboard taps | Yes (admin bot) | logs failure |
| `deleteMessage` | `admin/bot.py:_delete_message` | replace the panel message instead of spamming | Yes (admin bot) | ignored on failure |
| `setChatMenuButton` | `admin/bot.py:_send_menu` | menu button for the glass panel | Yes (admin bot) | ignored on failure |
| `setMyCommands` | `admin/bot.py:register_commands` | register `/` commands | Yes at startup | non-strict by default |

Not used anywhere in `mpp/`: `sendVideo`, `sendAudio`, `sendAnimation`,
`copyMessage`, `getFile`, `getWebhookInfo`, `setWebhook`, `getChatAdministrators`,
`exportChatInviteLink`, `leaveChat`, `getChatMemberCount`, payments, stories.

## 2. Non-Telegram network integrations

| Integration | Status | Where | Notes |
|---|---|---|---|
| Bale bot API (`https://tapi.bale.ai/.../sendMessage`) | B — present, disabled | `platforms/bale.py`, `bale_rubika.py` | `[bale] enabled = false`; untested live |
| Rubika bot API v3 (`https://botapi.rubika.ir/v3/.../sendMessage`) | B — present, disabled | `platforms/rubika.py` | `[rubika] enabled = false`; untested live |
| Instagram Graph API | D — planned, deliberately blocked | `platforms/instagram.py` | requires a public media URL, forbidden by policy |
| Local dashboard HTTP (`127.0.0.1:8765`) | A — active when started | `dashboard.py` | POST requires `X-MPP-Token`; GET embeds the token |
| Telegram Desktop JSON export | A — file import | `import-destinations`, `list-export` | local file only, no network |
| SOCKS5 / HTTP proxy for Bot API | A — optional | `platforms/proxy.py` | custom SOCKS5 HTTPS handler; HTTP proxy via urllib env |
| VPN route probe | A — optional | `network/vpn.py` + `telegram_dc_validator` | validates Telegram datacenter reachability; currently disabled |
| SQLite | A | `data/mpp.db` | local only |
| PostgreSQL / Docker / FastAPI (saas) | B — separate project | `saas/**` | not part of the forwarder; requires Docker |
| `https://api.telegram.org` direct | A | `TelegramConfig.api_base` | overridable (tests use fake base) |

No email, SMS, payment, analytics, cloud storage, or other third-party API is
used by the Windows application.

## 3. Forbidden-technology scan (explicit)

| Technology | Present? | Where | On publishing path? |
|---|---|---|---|
| Telethon | **YES** (optional dependency + code) | `mpp/platforms/telegram_session.py`, `telegram_joiner.py`, `mpp/cli.py` (`auth`, `join-links`, `export-invites`), `pyproject.toml [joiner/full]`, tests | **No** — imported lazily inside those commands only |
| MTProto | YES (through Telethon) | same as above; `saas/app/telegram/user_session.py` | No |
| `api_id` / `api_hash` | YES | `mpp/config.py:TelegramConfig`, `config/settings.toml` (placeholder `0`/empty), env `MPP_TELEGRAM_API_ID/HASH` | Used only by the joiner/session commands |
| Phone-number login | YES (code path) | `cli.py auth`, `telegram_session.py`, `join-links --phone` | No; requires explicit command |
| Personal user session file | YES | `data/user.session` path configured; no such file exists | No |
| Userbot / personal account in `saas` | YES | `saas/app/telegram/user_session.py`, CLI `userbot-login` | No (separate project) |
| Web admin panel | Localhost dashboard only (`127.0.0.1`) | `mpp/dashboard.py` | Not remote; `saas` has a web UI if used |

Conclusion: the **publishing path is Bot API only**, but Telethon/MTProto code,
configuration and CLI commands are present in the repository. This contradicts
the stated “no Telethon/MTProto anywhere” rule and is reported as B-03.

## 4. Dependencies

Runtime (`pyproject.toml`): `SQLAlchemy>=2.0`, `cryptography>=42`.
Optional extras: `Pillow>=10` (image conversion/demo), `openpyxl>=3.1`
(Excel export), `telethon>=1.36` (joiner only — forbidden path).
Dev: `pytest>=8`, `pytest-cov>=5`.
`requirements.txt` mirrors this and **includes Telethon uncommented**.

Windows standard library usage: `ctypes`/DPAPI, `tkinter`, `sqlite3`,
`urllib`, `socket`, `tomllib`, `asyncio`.

No packaging config for a standalone `.exe` (PyInstaller etc.) was found;
installation is a venv + editable install. Windows helper scripts:
`scripts/windows/install.ps1`, `register_tasks.ps1`, `start_publisher.bat`,
`start_dashboard.bat`, `unregister_tasks.ps1`.

## 5. Authentication mechanisms

* Telegram: bot token only, AES-256-GCM encrypted at rest (AAD bound to the
  account), master key in `data/keys/master.key` (DPAPI-protected on Windows,
  plaintext fallback allowed by current config).
* Dashboard: random `secrets.token_urlsafe(24)` per process, required in the
  `X-MPP-Token` header for POST/state-changing endpoints.
* Admin bot: allow-list `telegram.admin_ids`.
* No OAuth, JWT, passwords, or remote API authentication exists on the
  publishing path.
