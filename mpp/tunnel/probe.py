"""Read-only tunnel verification (`mpp proxy test`).

Only ``getMe`` calls are made: one for the Bot API token and, when a personal
session exists, one for the user account. Nothing is sent to any group and no
token, phone number or session content is printed or stored.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from ..platforms.proxy import ProxyUnavailable, listener_ready
from . import store

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record(config, payload: dict[str, Any]) -> dict[str, Any]:
    folder = store.ensure_store_dir(store.proxy_store_dir(config))
    # getMe results are public identities; the token/phone never reach this file.
    store.write_secret_file(
        folder / store.LAST_TEST_NAME, json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return payload


def _bot_api_check(config) -> dict[str, Any]:
    from ..app import App

    app = App(config, configure_logs=False)
    try:
        adapter = app.adapters.get("telegram:bot")
        if adapter is None:
            return {"ok": False, "error": "no Telegram bot token is configured"}
        if not getattr(adapter, "enabled", False):
            return {"ok": False, "error": "the Telegram bot adapter is disabled"}
        started = time.monotonic()
        try:
            me = asyncio.run(adapter.get_me())
        except ProxyUnavailable:
            return {
                "ok": False,
                "error": "the local tunnel listener is not reachable (fail closed)",
            }
        except Exception as exc:  # noqa: BLE001 - report, never crash the CLI
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {
            "ok": True,
            "ms": int((time.monotonic() - started) * 1000),
            "username": str(me.get("username") or ""),
        }
    finally:
        app.close()


def _user_check(config) -> dict[str, Any]:
    from ..platforms.telegram import user_adapter
    from ..platforms.telegram_session import is_configured, session_file

    if not is_configured(config) or not session_file(config).exists():
        return {"ok": False, "skipped": True, "error": "no personal session to test"}
    started = time.monotonic()
    try:
        me = asyncio.run(user_adapter.describe_account(config))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": True,
        "ms": int((time.monotonic() - started) * 1000),
        "username": me.get("username", ""),
    }


def run_test(config) -> dict[str, Any]:
    proxy = config.proxy
    listener = listener_ready(proxy.host, int(proxy.socks_port)) or listener_ready(
        proxy.host, int(proxy.http_port)
    )
    payload: dict[str, Any] = {
        "at": _now(),
        "listener": f"{proxy.host}:{proxy.socks_port}",
        "http_listener": f"{proxy.host}:{proxy.http_port}",
        "listener_ready": listener,
        "required": bool(proxy.required),
    }
    if proxy.kind == "mtproto" and not listener:
        payload["note"] = (
            "an MTProto tunnel has no local listener; only the personal account "
            "uses it, and the Bot API needs a SOCKS5/HTTP tunnel"
        )
    payload["bot_api"] = _bot_api_check(config)
    payload["user_session"] = _user_check(config)
    return _record(config, payload)
