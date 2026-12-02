"""Customization studio: theme/font/branding preferences persisted and applied."""

from __future__ import annotations

import pytest

from mpp import ui_preferences
from mpp.ui_preferences import PreferenceError


def test_defaults_cover_every_documented_option():
    prefs = ui_preferences.normalize({})
    assert prefs["theme"] == "obsidian"
    assert prefs["font_size"] == "medium"
    assert prefs["density"] == "comfortable"
    assert prefs["app_title"]
    assert prefs["brand_name"]
    assert set(ui_preferences.THEMES) >= {"obsidian", "cyber", "emerald", "royal"}
    assert set(ui_preferences.FONT_SIZES) == {"small", "medium", "large"}
    assert set(ui_preferences.DENSITIES) == {"compact", "comfortable"}


def test_four_presets_and_custom_colours_change_the_palette():
    for key in ui_preferences.THEMES:
        palette = ui_preferences.palette({"theme": key})
        assert palette["bg"].startswith("#") and palette["accent"].startswith("#")

    custom = ui_preferences.normalize(
        {"theme": "emerald", "accent": "#FF00AA", "background": "#101010"}
    )
    palette = ui_preferences.palette(custom)
    assert palette["accent"] == "#FF00AA"
    assert palette["bg"] == "#101010"


def test_unknown_theme_falls_back_and_bad_values_are_rejected():
    assert ui_preferences.normalize({"theme": "does-not-exist"})["theme"] == "obsidian"
    assert ui_preferences.normalize({"font_size": "huge"})["font_size"] == "medium"
    assert ui_preferences.normalize({"density": "wide"})["density"] == "comfortable"
    with pytest.raises(PreferenceError):
        ui_preferences.normalize({"accent": "red"})
    with pytest.raises(PreferenceError):
        ui_preferences.normalize({"message_template": "بدون جای‌نگهدار"})
    with pytest.raises(PreferenceError):
        ui_preferences.normalize({"hidden_panels": "bots"})


def test_preferences_roundtrip_through_the_database(app):
    saved = ui_preferences.save(
        app.db,
        {
            "theme": "royal",
            "accent": "#22D3EE",
            "font_family": "Vazirmatn",
            "font_size": "large",
            "density": "compact",
            "app_title": "مرکز کنترل من",
            "brand_name": "برند من",
            "message_template": "📣 {text}",
            "signature": "— تیم ما",
            "hidden_panels": ["audit"],
            "panel_order": ["customization", "dashboard"],
        },
    )
    assert saved["theme"] == "royal"
    loaded = ui_preferences.load(app.db)
    assert loaded == saved
    assert ui_preferences.DENSITIES[loaded["density"]] == 24
    assert ui_preferences.FONT_SIZES[loaded["font_size"]] == 12

    with app.db.session() as session:
        assert ui_preferences.load_from_session(session) == saved

    reset = ui_preferences.save(app.db, {})
    assert reset["theme"] == "obsidian"
    assert ui_preferences.load(app.db)["app_title"] == reset["app_title"]


def test_branding_template_and_signature_decorate_a_post_once():
    prefs = ui_preferences.normalize(
        {"message_template": "📣 {text}", "signature": "— تیم ما"}
    )
    decorated = ui_preferences.decorate_text("متن اصلی", prefs)
    assert decorated.startswith("📣 متن اصلی")
    assert decorated.endswith("— تیم ما")
    # Applying it again must not stack a second signature.
    assert ui_preferences.decorate_text(decorated, prefs).count("— تیم ما") == 1


def test_panel_layout_preferences_are_bounded():
    prefs = ui_preferences.normalize(
        {"hidden_panels": [f"panel-{index}" for index in range(50)]}
    )
    assert len(prefs["hidden_panels"]) == 30
    assert all(len(item) <= 40 for item in prefs["panel_order"])
