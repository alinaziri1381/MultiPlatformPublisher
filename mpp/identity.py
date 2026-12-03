"""One readable identity for every person shown in an owner-facing screen.

Telegram numeric ids are routing keys, not names. Panels, bot messages, reports
and audit rows must therefore render a person by name first, then username or
phone, and never by a raw id unless no human label exists at all.
"""

from __future__ import annotations

from typing import Any


def clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def username_label(value: Any) -> str:
    name = clean(value).lstrip("@")
    return f"@{name}" if name else ""


def phone_label(value: Any) -> str:
    raw = clean(value)
    if not raw:
        return ""
    digits = "".join(ch for ch in raw if ch.isdigit() or ch == "+")
    return digits or ""


def _technical(value: str) -> bool:
    text = clean(value)
    if not text:
        return True
    if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return True
    return text.startswith(("tg-", "customer:", "helper:", "manager:"))


def person_label(
    full_name: Any = "",
    *,
    username: Any = "",
    phone: Any = "",
    fallback: Any = "کاربر",
) -> str:
    """Name first; username/phone as secondary context; never a numeric id."""
    name = clean(full_name)
    handle = username_label(username)
    number = phone_label(phone)
    if not name:
        if handle:
            name = handle
        elif number:
            name = number
        elif not _technical(str(fallback or "")):
            name = clean(fallback)
        else:
            name = "کاربر بدون نام"
    extras = [item for item in (handle, number) if item and item != name]
    return name if not extras else f"{name} ({' · '.join(extras)})"


def _getter(source: Any):
    """One field accessor for dict rows and object/ORM rows alike."""
    if isinstance(source, dict):
        return source.get

    def get(key: str, default: Any = "") -> Any:
        return getattr(source, key, default)

    return get


def customer_label(customer: Any) -> str:
    if customer is None:
        return "مشتری بدون نام"
    get = _getter(customer)
    return person_label(
        get("display_name") or get("full_name") or get("name"),
        username=get("telegram_username") or get("username"),
        phone=get("phone_number") or get("phone"),
        fallback=get("code"),
    )


def helper_label(helper: Any) -> str:
    if helper is None:
        return "همکار بدون نام"
    get = _getter(helper)
    return person_label(
        get("full_name") or get("name"),
        username=get("username"),
        phone=get("phone_number"),
        fallback=get("telegram_user_id"),
    )


def destination_label(destination: Any) -> str:
    if destination is None:
        return "گروه بدون عنوان"
    if isinstance(destination, dict):
        title = destination.get("title")
        external = destination.get("external_id") or destination.get("username")
    else:
        title = getattr(destination, "title", "")
        external = getattr(destination, "external_id", "")
    name = clean(title)
    if name:
        return name
    handle = username_label(external)
    return handle or "گروه/کانال بدون عنوان"


def audit_actor(actor: Any) -> str:
    value = clean(actor)
    if not value:
        return "سیستم"
    if value.startswith("customer:"):
        return "مشتری"
    if value.startswith("manager:"):
        return "مدیر"
    if value == "system":
        return "سیستم"
    if value.isdigit():
        return "مدیر"
    return value


TARGET_FA = {
    "customer": "مشتری",
    "telegram_session": "سشن تلگرام",
    "destination": "مقصد",
    "source": "منبع",
    "publish_route": "مسیر انتشار",
    "account": "اکانت",
    "helper": "همکار",
    "delivery": "مرسوله",
}


__all__ = [
    "TARGET_FA",
    "audit_actor",
    "clean",
    "customer_label",
    "destination_label",
    "helper_label",
    "person_label",
    "phone_label",
    "username_label",
]
