"""Persisted appearance and branding preferences (desktop + web console).

Only presentation data lives here. Nothing secret is stored: the palette,
fonts, title, branding, message template, signature and panel layout are plain
owner preferences in the ``settings`` table under one JSON key.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .database.clock import utcnow
from .database.models import Setting

SETTING_KEY = "ui_preferences"
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

THEMES: dict[str, dict[str, str]] = {
    "obsidian": {
        "label": "Dark Obsidian",
        "bg": "#0B0F19", "panel": "#111827", "panel2": "#1B2436",
        "header": "#0E1422", "border": "#253247", "fg": "#E7EDF7",
        "muted": "#94A3B8", "accent": "#38BDF8", "ok": "#34D399",
        "warn": "#FBBF24", "bad": "#F87171", "select": "#1E3A5F",
        "field": "#0F172A",
    },
    "cyber": {
        "label": "Cyber Neon",
        "bg": "#05070F", "panel": "#0B1222", "panel2": "#111D33",
        "header": "#060B18", "border": "#1E3A5F", "fg": "#EAF6FF",
        "muted": "#8AA4C8", "accent": "#22D3EE", "ok": "#2DD4BF",
        "warn": "#FACC15", "bad": "#FB7185", "select": "#0E3A55",
        "field": "#08101F",
    },
    "emerald": {
        "label": "Emerald Dark",
        "bg": "#07110D", "panel": "#0C1A14", "panel2": "#12271D",
        "header": "#08140F", "border": "#1E4032", "fg": "#E7F6EE",
        "muted": "#8FB8A5", "accent": "#34D399", "ok": "#22C55E",
        "warn": "#FBBF24", "bad": "#F87171", "select": "#134E3A",
        "field": "#08160F",
    },
    "royal": {
        "label": "Royal Blue",
        "bg": "#080D1C", "panel": "#101A33", "panel2": "#18264A",
        "header": "#0A1226", "border": "#263A66", "fg": "#E8EEFF",
        "muted": "#94A7D0", "accent": "#60A5FA", "ok": "#34D399",
        "warn": "#FBBF24", "bad": "#F87171", "select": "#1E3A8A",
        "field": "#0A1228",
    },
}

DEFAULT_PREFERENCES: dict[str, Any] = {
    "theme": "obsidian",
    "accent": "",
    "background": "",
    "font_family": "Tahoma",
    "font_size": "medium",
    "density": "comfortable",
    "app_title": "MultiPlatformPublisher — مرکز کنترل میزکار",
    "brand_name": "MultiPlatformPublisher",
    # Everything a publisher needs to re-label the product for their own brand.
    # A "section" is a screen/panel key (e.g. "bots"); a platform name is the
    # display name of telegram/instagram/rubika in every list and report.
    "brand_tagline": "",
    "logo_path": "",
    "welcome_text": "",
    "support_contact": "",
    "section_labels": {},
    "platform_names": {},
    "message_template": "",
    "signature": "",
    "rewrite_source_links": False,
    "strip_phone_numbers": False,
    "banned_words": [],
    "hidden_panels": [],
    "panel_order": [],
}

FONT_SIZES = {"small": 9, "medium": 10, "large": 12}
DENSITIES = {"compact": 24, "comfortable": 30}


class PreferenceError(ValueError):
    pass


def _text(value: Any, maximum: int) -> str:
    return str(value or "").strip()[:maximum]


def _label_map(value: Any, title: str) -> dict[str, str]:
    """A ``{key: label}`` map for section/platform renaming.

    Empty values are dropped so a cleared field falls back to the built-in
    label instead of rendering a blank navigation item.
    """
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise PreferenceError(f"{title} باید نگاشت «کلید: متن» باشد.")
    result: dict[str, str] = {}
    for key, text in value.items():
        name = _text(key, 40)
        label = _text(text, 60)
        if name and label:
            result[name] = label
        if len(result) >= 60:
            break
    return result


def normalize(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        payload = {}
    prefs = dict(DEFAULT_PREFERENCES)
    theme = str(payload.get("theme") or prefs["theme"]).strip().lower()
    prefs["theme"] = theme if theme in THEMES else "obsidian"
    for key in ("accent", "background"):
        color = str(payload.get(key) or "").strip()
        if color and not HEX_RE.match(color):
            raise PreferenceError("رنگ سفارشی باید قالب #RRGGBB داشته باشد.")
        prefs[key] = color
    prefs["font_family"] = _text(payload.get("font_family") or "Tahoma", 64) or "Tahoma"
    size = str(payload.get("font_size") or "medium").lower()
    prefs["font_size"] = size if size in FONT_SIZES else "medium"
    density = str(payload.get("density") or "comfortable").lower()
    prefs["density"] = density if density in DENSITIES else "comfortable"
    prefs["app_title"] = _text(
        payload.get("app_title") or DEFAULT_PREFERENCES["app_title"], 160
    ) or DEFAULT_PREFERENCES["app_title"]
    prefs["brand_name"] = _text(
        payload.get("brand_name") or DEFAULT_PREFERENCES["brand_name"], 64
    ) or DEFAULT_PREFERENCES["brand_name"]
    prefs["brand_tagline"] = _text(payload.get("brand_tagline"), 120)
    prefs["logo_path"] = _text(payload.get("logo_path"), 512)
    prefs["welcome_text"] = _text(payload.get("welcome_text"), 600)
    prefs["support_contact"] = _text(payload.get("support_contact"), 120)
    prefs["section_labels"] = _label_map(
        payload.get("section_labels"), "برچسب بخش‌ها"
    )
    prefs["platform_names"] = _label_map(
        payload.get("platform_names"), "نام پلتفرم‌ها"
    )
    template = _text(payload.get("message_template"), 500)
    if template and "{text}" not in template:
        raise PreferenceError("قالب پیام باید شامل {text} باشد.")
    prefs["message_template"] = template
    prefs["signature"] = _text(payload.get("signature"), 300)
    prefs["rewrite_source_links"] = bool(payload.get("rewrite_source_links"))
    prefs["strip_phone_numbers"] = bool(payload.get("strip_phone_numbers"))
    words = payload.get("banned_words") or []
    if not isinstance(words, list):
        raise PreferenceError("فهرست کلمات ممنوعه باید آرایه باشد.")
    prefs["banned_words"] = [str(word)[:32] for word in words if str(word).strip()][:20]
    hidden = payload.get("hidden_panels") or []
    if not isinstance(hidden, list):
        raise PreferenceError("فهرست پنل‌های مخفی باید آرایه باشد.")
    prefs["hidden_panels"] = [str(item)[:40] for item in hidden][:30]
    order = payload.get("panel_order") or []
    if not isinstance(order, list):
        raise PreferenceError("ترتیب پنل‌ها باید آرایه باشد.")
    prefs["panel_order"] = [str(item)[:40] for item in order][:30]
    return prefs


def load_from_session(session) -> dict[str, Any]:
    """Read preferences inside an already-open transaction (delivery path)."""
    row = session.get(Setting, SETTING_KEY)
    if row is None:
        return normalize({})
    try:
        return normalize(json.loads(row.value_json))
    except (TypeError, ValueError, PreferenceError):
        return normalize({})


def load(db) -> dict[str, Any]:
    with db.session() as session:
        return load_from_session(session)


def save(db, payload: dict[str, Any]) -> dict[str, Any]:
    prefs = normalize(payload)
    with db.session() as session:
        row = session.get(Setting, SETTING_KEY)
        encoded = json.dumps(prefs, ensure_ascii=False)
        if row is None:
            session.add(Setting(key=SETTING_KEY, value_json=encoded))
        else:
            row.value_json = encoded
            row.updated_at = utcnow()
        session.commit()
    return prefs


def palette(prefs: dict[str, Any]) -> dict[str, str]:
    base = dict(THEMES.get(str(prefs.get("theme")), THEMES["obsidian"]))
    if prefs.get("accent"):
        base["accent"] = str(prefs["accent"])
    if prefs.get("background"):
        base["bg"] = str(prefs["background"])
    return base


def section_label(prefs: dict[str, Any], key: str, default: str = "") -> str:
    """Owner's label for a screen/panel, or the built-in one."""
    labels = prefs.get("section_labels") or {}
    return str(labels.get(key) or "").strip() or default


def platform_name(prefs: dict[str, Any], platform: str, default: str = "") -> str:
    """Owner's display name for a platform (telegram/instagram/…)."""
    names = prefs.get("platform_names") or {}
    return str(names.get(platform) or "").strip() or default or platform


def brand_header(prefs: dict[str, Any]) -> dict[str, str]:
    """The one dict every screen reads its brand strings from."""
    return {
        "app_title": str(prefs.get("app_title") or DEFAULT_PREFERENCES["app_title"]),
        "brand_name": str(prefs.get("brand_name") or DEFAULT_PREFERENCES["brand_name"]),
        "tagline": str(prefs.get("brand_tagline") or ""),
        "logo_path": str(prefs.get("logo_path") or ""),
        "support_contact": str(prefs.get("support_contact") or ""),
        "welcome_text": str(prefs.get("welcome_text") or ""),
    }


def decorate_text(text: str, prefs: dict[str, Any]) -> str:
    """Apply the owner's post template and automatic signature."""
    result = text or ""
    template = str(prefs.get("message_template") or "")
    if template:
        result = template.replace("{text}", result)
    signature = str(prefs.get("signature") or "")
    if signature and signature not in result:
        result = f"{result.rstrip()}\n\n{signature}".strip()
    return result
