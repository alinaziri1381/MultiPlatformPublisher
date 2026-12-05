"""The Digikala discount watcher's feed ("تخفیفان").

The watcher is a separate application: it finds discounts and exposes them as
JSON. This module only reads that JSON, normalises the handful of field names
a feed may use, and renders one short Telegram message per discount. Nothing
here talks to Telegram and nothing here touches the forwarder.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from typing import Any

# A single poll never floods a chat: the owner's watcher is trusted, but a
# broken feed must not turn into hundreds of messages.
MAX_ITEMS = 20
FETCH_TIMEOUT = 20

_LIST_KEYS = ("items", "discounts", "products", "results", "data")
_TITLE_KEYS = ("title", "name", "product_name", "product")
_URL_KEYS = ("url", "link", "product_url", "html_url")
_PRICE_KEYS = ("price", "current_price", "final_price", "new_price")
_OLD_PRICE_KEYS = ("old_price", "original_price", "regular_price", "before_price")
_PERCENT_KEYS = ("discount_percent", "discount", "percent", "off", "discount_rate")
_ID_KEYS = ("id", "code", "sku", "product_id", "dkp_id")

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _rows(payload: Any, depth: int = 0) -> list[dict[str, Any]]:
    """The list of items inside a feed, whichever wrapper it uses."""
    if depth > 3:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in _LIST_KEYS:
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _rows(value, depth + 1)
            if nested:
                return nested
    return []


def _first(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _amount(value: Any) -> int | None:
    """A price as a whole Toman number, tolerating separators and words."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value >= 0 else None
    raw = str(value).translate(_DIGITS)
    digits = re.sub(r"[^0-9]", "", raw)
    if not digits:
        return None
    parsed = int(digits)
    return parsed if parsed > 0 else None


def _percent(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    raw = str(value).translate(_DIGITS)
    match = re.search(r"\d+", raw)
    if not match:
        return None
    parsed = int(match.group())
    return parsed if 0 < parsed < 100 else None


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _external_id(item: dict[str, Any], title: str, url: str) -> str:
    raw = _first(item, _ID_KEYS)
    if raw not in (None, ""):
        return f"id:{_text(raw)}"[:300]
    digest = hashlib.sha1(f"{title}|{url}".encode("utf-8")).hexdigest()[:20]
    return f"hash:{digest}"


def is_http_url(value: Any) -> bool:
    return str(value or "").strip().startswith(("https://", "http://"))


def parse_feed(payload: Any) -> list[dict[str, Any]]:
    """Normalise every discount the feed lists (never fetched here)."""
    items: list[dict[str, Any]] = []
    for row in _rows(payload)[:MAX_ITEMS]:
        title = _text(_first(row, _TITLE_KEYS))
        url = _text(_first(row, _URL_KEYS))
        if not title:
            continue
        items.append(
            {
                "external_id": _external_id(row, title, url),
                "title": title[:400],
                "url": url[:1000],
                "price": _amount(_first(row, _PRICE_KEYS)),
                "old_price": _amount(_first(row, _OLD_PRICE_KEYS)),
                "discount_percent": _percent(_first(row, _PERCENT_KEYS)),
            }
        )
    return items


def fetch_feed(url: str, timeout: int = FETCH_TIMEOUT) -> Any:
    """Read the watcher's JSON feed once (blocking; call it in a thread)."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "personal-digital-hub",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def format_discount(item: dict[str, Any]) -> str:
    """One discount as a short Persian message; a URL is a button, not text."""
    lines = ["🏷 تخفیف تازه در دیجی‌کالا", "", _text(item.get("title"))]
    price = item.get("price")
    old_price = item.get("old_price")
    percent = item.get("discount_percent")
    if price and old_price:
        lines.append(f"💰 قیمت: {int(price):,} تومان — قبلاً {int(old_price):,} تومان")
    elif price:
        lines.append(f"💰 قیمت: {int(price):,} تومان")
    if percent:
        lines.append(f"🔻 {int(percent)}٪ تخفیف")
    return "\n".join(line for line in lines if line.strip())


__all__ = [
    "MAX_ITEMS",
    "fetch_feed",
    "format_discount",
    "is_http_url",
    "parse_feed",
]
