"""Error taxonomy for every delivery outcome.

The engine must never guess. Every error code is assigned exactly one class:

- ``temporary``  the same request may succeed later (network blip, FloodWait,
  5xx, unknown-but-definitely-not-sent).
- ``permanent``  retrying the identical request cannot succeed (invalid
  destination, bot removed/blocked, missing rights, deleted source message).
  These are stopped and left for a manager, never retried automatically.
- ``ambiguous``  the request may or may not have reached Telegram. It is never
  resent automatically because that would duplicate the post.

A manager may still requeue a permanent/permission delivery explicitly after
fixing the cause; the engine itself never does.
"""

from __future__ import annotations

from enum import Enum


class ErrorClass(str, Enum):
    PERMANENT = "permanent"
    TEMPORARY = "temporary"
    AMBIGUOUS = "ambiguous"


# Codes produced by the delivery manager / adapters.
PERMANENT_CODES: frozenset[str] = frozenset(
    {
        "PERMISSION_DENIED",
        "BOT_NOT_MEMBER",
        "BOT_REMOVED",
        "BOT_BLOCKED",
        "BOT_NOT_ADMIN",
        "DESTINATION_INVALID",
        "DESTINATION_NOT_FOUND",
        "CHAT_WRITE_FORBIDDEN",
        "INVALID_REQUEST",
        "UNAUTHORIZED",
        "FEATURE_DISABLED",
        "ADAPTER_UNAVAILABLE",
        "FORWARD_SOURCE_MISSING",
        "FORWARD_SOURCE_UNVERIFIED",
        "FORWARD_SOURCE_DELETED",
        "SOURCE_MESSAGE_DELETED",
        "STORY_NOT_SUPPORTED",
        "FORWARD_UNSUPPORTED",
        "EMPTY_MESSAGE",
        "MEDIA_MISSING",
        "MEDIA_UNREADABLE",
        "CAPTION_TOO_LONG",
        "FILE_TOO_LARGE",
        "IMAGE_TOO_LARGE",
        "ALBUM_TOO_LARGE",
        "MIME_NOT_ALLOWED",
        "PERMISSION_UNKNOWN",
        "MANAGER_REJECTED",
        # Pre-send customer gate (balance / quota / status).
        "CUSTOMER_SUSPENDED",
        "CUSTOMER_QUOTA_EXHAUSTED",
        "CUSTOMER_NO_BALANCE",
    }
)

TEMPORARY_CODES: frozenset[str] = frozenset(
    {
        "FLOOD_WAIT",
        "TELEGRAM_SERVER_ERROR",
        "NETWORK_ERROR",
        "RATE_LIMITED",
        # Local tunnel outage: the delivery waits (pending), never fails.
        "TUNNEL_DOWN",
        "PROXY_UNAVAILABLE",
    }
)

AMBIGUOUS_CODES: frozenset[str] = frozenset(
    {
        "ADAPTER_EXCEPTION",
        "STALE_CLAIM",
        "INTERRUPTED_BY_RESTART",
        "SIMULATED_TIMEOUT",
        "TIMEOUT",
    }
)

# Terminal permanent errors: even a manager retry is pointless because the
# original content no longer exists upstream.
TERMINAL_CODES: frozenset[str] = frozenset(
    {
        "FORWARD_SOURCE_DELETED",
        "SOURCE_MESSAGE_DELETED",
    }
)


def classify(code: str | None) -> ErrorClass:
    """Classify an engine error code; unknown codes are treated conservatively."""
    if not code:
        return ErrorClass.TEMPORARY
    normalized = code.strip().upper()
    if normalized in PERMANENT_CODES:
        return ErrorClass.PERMANENT
    if normalized in AMBIGUOUS_CODES:
        return ErrorClass.AMBIGUOUS
    if normalized in TEMPORARY_CODES:
        return ErrorClass.TEMPORARY
    # Telegram HTTP-style codes produced by an adapter (e.g. TELEGRAM_500).
    # 4xx are definitive client errors; 5xx may recover.
    if normalized.startswith("TELEGRAM_"):
        digits = normalized.removeprefix("TELEGRAM_")
        if digits.isdigit():
            http = int(digits)
            if 400 <= http < 500:
                return ErrorClass.PERMANENT
            if http >= 500:
                return ErrorClass.TEMPORARY
    return ErrorClass.TEMPORARY


def is_terminal(code: str | None) -> bool:
    return bool(code) and code.strip().upper() in TERMINAL_CODES


def may_retry(code: str | None) -> bool:
    """Automatic retry is allowed only for temporary, non-ambiguous errors."""
    return classify(code) is ErrorClass.TEMPORARY


def outcome_class(status: str, code: str | None) -> ErrorClass | None:
    """Full classification of a PublishResult (status + error code)."""
    if status == "published":
        return None
    if status in {"unknown_result", "stopped"}:
        return ErrorClass.AMBIGUOUS if status == "unknown_result" else None
    return classify(code)


# --- Telegram Bot API error translation --------------------------------------
# Telegram returns a human readable `description`; match the documented
# phrases so the operator sees why a destination is dead, not "TELEGRAM_400".
_TELEGRAM_DESCRIPTION_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        (
            "message to forward not found",
            "message to be forwarded not found",
            "message can't be forwarded",
            "message can not be forwarded",
            "message_id_invalid",
        ),
        "FORWARD_SOURCE_DELETED",
        "failed",
    ),
    (
        (
            "chat not found",
            "peer_id_invalid",
            "chat_id_invalid",
            "chat is not found",
        ),
        "DESTINATION_INVALID",
        "needs_manager_review",
    ),
    (
        (
            "bot is not a member",
            "bot was kicked",
            "bot was blocked by the user",
            "user is deactivated",
            "have no rights to send",
            "not enough rights",
            "chat_write_forbidden",
            "chat_send_media_forbidden",
            "not enough rights to send",
        ),
        "BOT_REMOVED",
        "needs_manager_review",
    ),
    (
        ("message is too long", "message caption is too long"),
        "CAPTION_TOO_LONG",
        "needs_manager_review",
    ),
    (
        ("unauthorized", "invalid token"),
        "UNAUTHORIZED",
        "needs_manager_review",
    ),
)


def telegram_error(http_code: int | None, description: str) -> tuple[str, str]:
    """Map a Telegram API error to (engine_code, delivery_status).

    The returned status is either ``needs_manager_review`` (permanent, fixable
    by the operator) or ``failed`` (terminal; the engine will not retry it).
    Temporary errors (429/5xx) are produced by the adapter itself and are not
    routed through this function.
    """
    text = (description or "").strip().lower()
    for phrases, code, status in _TELEGRAM_DESCRIPTION_RULES:
        if any(phrase in text for phrase in phrases):
            return code, status
    if http_code == 400:
        return "INVALID_REQUEST", "needs_manager_review"
    if http_code == 401:
        return "UNAUTHORIZED", "needs_manager_review"
    if http_code == 403:
        return "PERMISSION_DENIED", "needs_manager_review"
    if http_code == 404:
        return "DESTINATION_NOT_FOUND", "needs_manager_review"
    if http_code is not None and 400 <= http_code < 500:
        return f"TELEGRAM_{http_code}", "needs_manager_review"
    return f"TELEGRAM_{http_code or 'ERROR'}", "failed"
