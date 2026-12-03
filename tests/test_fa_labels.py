"""One Persian label table, used by every interface (no per-UI copies)."""

from __future__ import annotations

import re

from mpp import dashboard_ui
from mpp.dashboard import _console_payload
from mpp.fa_labels import (
    ACCOUNT_HEALTH_FA,
    DESTINATION_KIND_FA,
    PAYMENT_STATUS_FA,
    PLATFORM_FA,
    STATUS_FA,
    kind_fa,
    labels_payload,
    platform_fa,
    status_fa,
)

PERSIAN = re.compile(r"[\u0600-\u06FF]")


def _console_html() -> str:
    return next(
        value
        for value in vars(dashboard_ui).values()
        if isinstance(value, str) and "function labelMap" in value
    )


def test_every_shared_label_is_persian():
    for table in (
        STATUS_FA,
        PAYMENT_STATUS_FA,
        ACCOUNT_HEALTH_FA,
        PLATFORM_FA,
        DESTINATION_KIND_FA,
    ):
        assert table
        for key, value in table.items():
            assert key == key.lower(), key
            assert PERSIAN.search(value), (key, value)


def test_unknown_values_pass_through_and_known_ones_translate():
    assert status_fa("ACTIVE") == "فعال"
    assert status_fa("pending_payment") == "در انتظار پرداخت"
    assert status_fa("brand_new") == "brand_new"
    assert status_fa(None) == "—"
    assert platform_fa("TELEGRAM") == "تلگرام"
    assert kind_fa("channel") == "کانال"


def test_interfaces_reuse_the_shared_table():
    from mpp import sub_bots
    from mpp.admin import desktop
    from mpp.customers import onboarding, payments, service

    assert service.STATUS_FA is STATUS_FA
    assert sub_bots.STATUS_FA is STATUS_FA
    from mpp.app import STATUS_LABELS_FA as delivery_labels
    from mpp.monitoring import STATUS_LABELS_FA as health_labels

    assert payments.STATUS_FA is PAYMENT_STATUS_FA
    assert onboarding.STATUS_FA is STATUS_FA
    assert delivery_labels is STATUS_FA
    assert health_labels is ACCOUNT_HEALTH_FA
    # The old per-screen tables are gone, not aliased under new names.
    for name in (
        "BOT_STATUS_FA",
        "SESSION_STATUS_FA",
        "TUNNEL_STATUS_FA",
        "HELPER_STATUS_FA",
        "DELIVERY_STATUS_FA",
        "CHAIN_STATUS_FA",
        "fa_status",
    ):
        assert not hasattr(desktop, name), name


def test_console_payload_ships_the_labels(app):
    payload = _console_payload(app)
    labels = payload["labels"]
    assert labels["status"] == STATUS_FA
    assert labels["platform"] == PLATFORM_FA
    assert labels["kind"] == DESTINATION_KIND_FA
    assert labels_payload()["status"]["pending"] == "در انتظار"


def test_console_javascript_keeps_no_label_table():
    html = _console_html()
    assert "function labelMap" in html
    assert "const FA_STATUS" not in html
    assert "const FA_PLATFORM" not in html
    assert "data.labels" in html
