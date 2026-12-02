"""Text rewriting applied to forwarded posts before they reach a destination.

Two owner-controlled, opt-in rules live here:

* ``rewrite_source_links`` — replace the source channel's ``@name`` / ``t.me``
  links with the destination's own identity, so a forwarded post does not
  advertise the channel it was copied from.
* ``strip_phone_numbers`` / ``banned_words`` — remove contact numbers and a
  short owner list of advertising words.

The module is pure: no database, no configuration object, no network. The
delivery pipeline loads the owner preferences and passes them in.
"""

from __future__ import annotations

import re
from typing import Any

DEFAULT_POLICY: dict[str, Any] = {
    "rewrite_source_links": False,
    "strip_phone_numbers": False,
    "banned_words": [],
}

# Iranian mobile numbers with optional country/leading zero; kept deliberately
# narrow so prices and message ids are not destroyed.
PHONE_RE = re.compile(r"(?<![\d])(?:\+98|0098|98|0)?9\d{9}(?![\d])")
MAX_BANNED_WORDS = 20
MAX_WORD_LENGTH = 32


def normalize_policy(payload: dict[str, Any] | None) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    words: list[str] = []
    raw = payload.get("banned_words")
    if isinstance(raw, list):
        for item in raw:
            word = str(item or "").strip()[:MAX_WORD_LENGTH]
            if word and word not in words:
                words.append(word)
    return {
        "rewrite_source_links": bool(payload.get("rewrite_source_links")),
        "strip_phone_numbers": bool(payload.get("strip_phone_numbers")),
        "banned_words": words[:MAX_BANNED_WORDS],
    }


def _source_patterns(source_refs: list[str]) -> list[re.Pattern[str]]:
    patterns: list[re.Pattern[str]] = []
    seen: set[str] = set()
    for raw in source_refs:
        name = str(raw or "").strip().lstrip("@")
        if not name:
            continue
        for token in (name, f"https://t.me/{name}", f"t.me/{name}"):
            if token in seen:
                continue
            seen.add(token)
            patterns.append(
                re.compile(r"(?<![\w/])" + re.escape("@" + token if token == name else token) + r"(?![\w])", re.IGNORECASE)
            )
    return patterns


def apply_text_policy(
    text: str,
    *,
    source_refs: list[str] | None = None,
    replacement: str = "",
    policy: dict[str, Any] | None = None,
) -> str:
    """Return the post text after the enabled rules; never truncates."""
    result = text or ""
    rules = normalize_policy(policy)
    replacement = (replacement or "").strip()
    if rules["rewrite_source_links"] and replacement:
        for pattern in _source_patterns(source_refs or []):
            result = pattern.sub(replacement, result)
    if rules["strip_phone_numbers"]:
        result = PHONE_RE.sub("", result)
    for word in rules["banned_words"]:
        result = re.sub(re.escape(word), "***", result, flags=re.IGNORECASE)
    # A removed token can leave doubled spaces; keep line structure intact.
    return re.sub(r"[ \t]{2,}", " ", result).strip()
