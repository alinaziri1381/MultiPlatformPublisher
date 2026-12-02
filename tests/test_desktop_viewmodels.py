from __future__ import annotations

from datetime import timedelta

from mpp.admin import viewmodels as vm
from mpp.database import Delivery
from mpp.database.clock import utcnow
from tests.conftest import make_delivery


def _card(data: dict, key: str) -> dict:
    return next(card for card in data["cards"] if card["key"] == key)


def test_dashboard_view_uses_live_values_and_persian_digits(app):
    data = vm.dashboard(app)
    keys = [card["key"] for card in data["cards"]]
    assert keys == [
        "app", "forward", "collector", "network", "queue", "pending",
        "published", "failed", "temp_errors", "perm_errors", "last_success", "unknown",
    ]
    assert _card(data, "app")["value"] == "در حال اجرا"
    assert _card(data, "published")["value"] == "۰"
    assert _card(data, "forward")["value"] == "فعال"
    assert data["status"]["mock_mode"] is True
    assert vm.fa_digits(1234) == "۱۲۳۴"
    assert vm.fa_int(1234) == "۱٬۲۳۴"


def test_dashboard_view_reflects_global_stop_and_pause(app):
    app.set_global_stop(True)
    data = vm.dashboard(app)
    assert data["health"]["key"] == "stopped"
    assert _card(data, "forward")["value"] == "توقف سراسری"

    app.set_global_stop(False)
    app.pause_forwarding()
    data = vm.dashboard(app)
    assert data["health"]["key"] == "attention"
    assert _card(data, "forward")["value"] == "مکث‌داده‌شده"
    assert any("مکث" in reason for reason in data["health"]["reasons"])
    app.resume_forwarding()


def test_groups_view_and_error_view(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@vm-group", suffix="vm-1"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "needs_manager_review"
        delivery.last_error_code = "PERMISSION_DENIED"
        delivery.updated_at = utcnow()
        session.commit()

    rows = vm.groups(app, filter_text="vm-group")
    assert len(rows) == 1
    assert rows[0]["status_fa"] == "خطای دائمی"
    assert rows[0]["pending_fa"] == "۰"
    assert rows[0]["permission_fa"] == "رد شده"
    assert vm.groups(app, filter_text="does-not-exist") == []
    assert vm.groups(app, status_key="healthy") == []

    errors = vm.errors(app)
    assert errors and errors[0]["error_class_fa"] == "دائمی"
    assert errors[0]["recovery"] == "منتظر تصمیم مدیر"
    assert vm.errors(app, "temporary") == []


def test_customer_views_format_balances_and_ledgers(app, source_id):
    customer = app.customers.create_customer(
        "vm-cust", display_name="مشتری آزمایشی", initial_credits=2, quota_limit=4
    )
    destination = make_delivery(
        app, source_id, destination_external_id="@@vm-cust-group", suffix="vm-2"
    )
    app.customers.link_destination(destination.destination_id, customer["id"])

    rows = vm.customers(app)
    assert rows[0]["name"] == "مشتری آزمایشی"
    assert rows[0]["balance_fa"] == "۲"
    assert rows[0]["quota_fa"] == "۰ از ۴"

    detail = vm.customer_detail(app, customer["id"])
    assert detail is not None
    assert detail["quota_remaining_fa"] == "۴"
    assert detail["status_fa"] == "فعال"

    ledger = vm.credit_transactions(app, customer["id"])
    assert ledger[0]["amount_fa"] == "+۲"
    assert ledger[0]["notify_fa"] == "در انتظار"

    assert vm.customer_detail(app, 999999) is None


def test_emergency_view_tracks_the_backend(app):
    data = vm.emergency(app)
    assert data["global_stop"] is False
    assert data["mock_mode"] is True
    app.set_global_stop(True)
    assert vm.emergency(app)["global_stop"] is True
    app.set_global_stop(False)


def test_diagnostics_view_never_leaks_secrets(app, source_id):
    make_delivery(app, source_id, destination_external_id="@@vm-diag", suffix="vm-3")
    data = vm.diagnostics(app)
    labels = [row["label"] for row in data["rows"]]
    assert "پایگاه داده" in labels
    assert "Task Scheduler" in labels
    assert "محل لاگ‌ها" in labels
    assert "سیاست رازها" in labels

    text = " ".join(str(row["value"]) for row in data["rows"])
    import re

    assert not re.search(r"\d{8,12}:[A-Za-z0-9_-]{30,}", text)
    assert "token_ciphertext" not in text


def test_group_view_shows_temporary_retry(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@vm-retry", suffix="vm-4"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "pending"
        delivery.last_error_code = "FLOOD_WAIT"
        delivery.not_before = utcnow() + timedelta(seconds=45)
        session.commit()
    row = next(r for r in vm.groups(app) if r["external_id"] == "@@vm-retry")
    assert row["status_fa"] == "کاهش موقت"
    assert row["error_class_fa"] == "موقت"
    assert row["retry_fa"] != "—"
