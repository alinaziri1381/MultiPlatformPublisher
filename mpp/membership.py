"""Forced channel membership: a user must join before a bot answers.

Telegram only lets a bot read channel members when the bot is an
administrator there. Any API failure therefore fails **open** (the user is
let through) so a misconfigured channel can never lock every customer out;
the error is logged so the owner can fix the channel admin rights.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

REQUIRED_CHANNEL_USERNAME = "atuoforw"
REQUIRED_CHANNEL_URL = f"https://t.me/{REQUIRED_CHANNEL_USERNAME}"
REQUIRED_CHANNEL_TITLE = "کانال رسمی سامانه فورواردر"

JOIN_BUTTON = {"text": "📣 عضویت در کانال", "url": REQUIRED_CHANNEL_URL}
CHECK_BUTTON = {"text": "✅ عضو شدم، بررسی کن", "callback_data": "join:check"}
GATE_MARKUP: dict[str, Any] = {
    "inline_keyboard": [[dict(JOIN_BUTTON)], [dict(CHECK_BUTTON)]]
}
GATE_TEXT = (
    "🔒 برای استفاده از ربات، اول باید عضو کانال رسمی ما باشید.\n\n"
    f"1️⃣ روی «📣 عضویت در کانال» بزنید و در {REQUIRED_CHANNEL_TITLE} عضو شوید.\n"
    "2️⃣ برگردید و «✅ عضو شدم، بررسی کن» را بزنید.\n\n"
    f"🔗 {REQUIRED_CHANNEL_URL}"
)

MEMBER_STATUSES = {"creator", "administrator", "member"}
Transport = Callable[..., dict[str, Any]]


def is_member(call: Transport, user_id: Any) -> bool | None:
    """True/False for a clean answer, None when Telegram could not tell us."""
    try:
        value = int(str(user_id).strip())
    except (TypeError, ValueError):
        return None
    try:
        payload = call(
            "getChatMember",
            {"chat_id": f"@{REQUIRED_CHANNEL_USERNAME}", "user_id": value},
        )
    except Exception as exc:  # noqa: BLE001 - fail open, but say why
        log.warning(
            "channel membership check failed for user %s: %s: %s",
            value, type(exc).__name__, exc,
        )
        return None
    if not payload.get("ok"):
        log.warning(
            "getChatMember refused: %s (is the bot an admin in @%s?)",
            payload.get("description", ""), REQUIRED_CHANNEL_USERNAME,
        )
        return None
    result = payload.get("result") or {}
    status = str(result.get("status") or "")
    if status == "restricted":
        return bool(result.get("is_member"))
    if status == "left" or status == "kicked":
        return False
    return status in MEMBER_STATUSES


class MembershipGate:
    """Cached membership checks, so an active chat costs one call per TTL."""

    def __init__(self, call: Transport, ttl: float = 300.0) -> None:
        self._call = call
        self._ttl = float(ttl)
        self._cache: dict[int, tuple[float, bool | None]] = {}

    def check(self, user_id: Any, *, refresh: bool = False) -> bool | None:
        try:
            key = int(str(user_id).strip())
        except (TypeError, ValueError):
            return None
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached and not refresh and now - cached[0] < self._ttl:
            return cached[1]
        value = is_member(self._call, key)
        # Only a clean answer is cached; a transient API failure is retried.
        if value is not None:
            self._cache[key] = (now, value)
        return value

    def forget(self, user_id: Any) -> None:
        try:
            self._cache.pop(int(str(user_id).strip()), None)
        except (TypeError, ValueError):
            return


def gate_reply() -> tuple[str, dict[str, Any]]:
    return GATE_TEXT, {"inline_keyboard": [list(row) for row in GATE_MARKUP["inline_keyboard"]]}
