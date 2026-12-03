"""Owner branding (every label editable) and the one-time app API pair.

The publisher renames the product for their own brand, and a single
owner-level ``api_id``/``api_hash`` pair serves every customer login so no
customer is ever asked for Telegram app credentials.
"""

from __future__ import annotations

import pytest

from mpp import ui_preferences


def test_branding_fields_round_trip():
    prefs = ui_preferences.normalize(
        {
            "brand_name": "شبکهٔ من",
            "brand_tagline": "لینک‌سازی حرفه‌ای",
            "logo_path": "C:/brand/logo.png",
            "welcome_text": "خوش آمدید",
            "support_contact": "@support",
            "section_labels": {"bots": "ربات‌های من", "": "خالی", "ai": "   "},
            "platform_names": {"telegram": "تلگرام", "instagram": "اینستاگرام"},
        }
    )
    assert prefs["brand_name"] == "شبکهٔ من"
    assert prefs["brand_tagline"] == "لینک‌سازی حرفه‌ای"
    # Empty keys and empty labels are dropped so the built-in label survives.
    assert prefs["section_labels"] == {"bots": "ربات‌های من"}

    assert ui_preferences.section_label(prefs, "bots", "ربات‌ها") == "ربات‌های من"
    assert ui_preferences.section_label(prefs, "ai", "دستیار") == "دستیار"
    assert ui_preferences.platform_name(prefs, "telegram", "TELEGRAM") == "تلگرام"
    assert ui_preferences.platform_name(prefs, "rubika") == "rubika"

    header = ui_preferences.brand_header(prefs)
    assert header["brand_name"] == "شبکهٔ من"
    assert header["tagline"] == "لینک‌سازی حرفه‌ای"
    assert header["logo_path"] == "C:/brand/logo.png"
    assert header["support_contact"] == "@support"


def test_branding_defaults_keep_the_product_identity():
    header = ui_preferences.brand_header(ui_preferences.normalize({}))
    assert header["brand_name"] == "MultiPlatformPublisher"
    assert header["tagline"] == ""
    assert ui_preferences.section_label({}, "overview", "داشبورد") == "داشبورد"


def test_branding_rejects_a_non_map_label_field():
    with pytest.raises(ui_preferences.PreferenceError):
        ui_preferences.normalize({"section_labels": ["bots"]})


def test_branding_survives_storage(app):
    ui_preferences.save(
        app.db,
        {
            "brand_name": "برند تست",
            "brand_tagline": "شعار",
            "section_labels": {"bots": "ربات‌ها"},
            "platform_names": {"bale": "بله"},
        },
    )
    loaded = ui_preferences.load(app.db)
    assert loaded["brand_name"] == "برند تست"
    assert loaded["section_labels"] == {"bots": "ربات‌ها"}
    assert loaded["platform_names"] == {"bale": "بله"}


def test_console_payload_publishes_the_branding(app):
    from mpp.dashboard import _console_payload

    ui_preferences.save(app.db, {"brand_name": "برند کنسول", "brand_tagline": "یک خط"})
    payload = _console_payload(app)
    assert payload["preferences"]["brand_name"] == "برند کنسول"
    assert payload["preferences"]["brand_tagline"] == "یک خط"


def test_one_app_pair_serves_every_login(app):
    """No customer ever needs api_id/api_hash: the stored pair is adopted."""
    assert app.config.telegram.api_id == 0
    credential = app.api_credentials.add("owner-app", 4242, "b" * 32, actor="test")
    adopted = app.apply_stored_api_pair()
    assert adopted == credential["id"]
    assert app.config.telegram.api_id == 4242
    assert app.config.telegram.api_hash == "b" * 32
    # A new customer session is registered without asking for any pair: the
    # owner's stored credential is chosen automatically.
    session = app.sessions.register("customer-phone", phone="+10000000000")
    assert session["id"] > 0
    assert any(row["id"] == session["id"] for row in app.sessions.list_sessions())
