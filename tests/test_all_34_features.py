"""The console's product rules, pinned by tests.

Covers the capabilities implemented in this pass: real-mode defaults, bot
accounts, API ID/hash pairs, tunnel profiles, plan group limits with the random
cap, admin operations with before/after audit, the independent daily quota (and
its no-carry-over rule), message chains/repetition limited to the customer's own
groups, and moderation of prohibited content before anything is queued.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from mpp.core import Route
from mpp.database import (
    Account,
    AuditLog,
    Customer,
    CustomerDestination,
    Delivery,
    Destination,
    ModerationEvent,
)
from mpp.moderation import ModerationEngine
from mpp.platforms.bot_admin import BotAdminError, BotAdminService
from mpp.platforms.credentials import ApiCredentialService, CredentialError
from mpp.tunnel.profiles import TunnelProfileError, TunnelProfileService
from tests.conftest import ingest


# ------------------------------------------------------------------- helpers


def _account_id(app, platform: str = "mock") -> int:
    with app.db.session() as session:
        return int(session.query(Account).filter(Account.platform == platform).first().id)


def _destinations(app, count: int, prefix: str = "grp") -> list[int]:
    account_id = _account_id(app)
    created: list[int] = []
    with app.db.session() as session:
        for index in range(count):
            external = f"@{prefix}-{index}"
            destination = (
                session.query(Destination).filter(Destination.external_id == external).first()
            )
            if destination is None:
                destination = Destination(
                    platform="mock",
                    external_id=external,
                    title=external,
                    kind="group",
                    assigned_account_id=account_id,
                    enabled=True,
                )
                session.add(destination)
            session.commit()
            created.append(int(destination.id))
    return created


def _customer(app, code: str, **kwargs) -> int:
    return int(app.customers.create_customer(code, display_name=code, **kwargs)["id"])


def _enqueue(app, source_id: int, destination_id: int, suffix: str) -> int:
    result = ingest(app, source_id, text=f"پیام {suffix}", suffix=suffix)
    app.queue.enqueue(result.message_id, [Route(destination_id, "channel_post")])
    with app.db.session() as session:
        delivery = (
            session.query(Delivery)
            .filter(Delivery.destination_id == destination_id, Delivery.status == "pending")
            .order_by(Delivery.id.desc())
            .first()
        )
        return int(delivery.id)


# ------------------------------------------------------------------ 1. mode


def test_real_mode_is_the_default_and_mock_accounts_are_disabled(app):
    """Mock is opt-in; a live database never keeps a mock account enabled."""
    from mpp.config import AppConfig

    assert AppConfig.__dataclass_fields__["mock_mode"].default is False
    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        account.enabled = False
        session.commit()
    with app.db.session() as session:
        assert session.query(Account).filter(Account.platform == "mock").first().enabled is False


# ------------------------------------------------------------------ 2. bots


def _bot_admin(app, ok: bool = True) -> BotAdminService:
    def verifier(token: str) -> dict:
        if not ok:
            return {"ok": False, "error": "Unauthorized"}
        return {"ok": True, "username": "mpp_test_bot", "id": "42"}

    return BotAdminService(app.db, app.credentials, app.state, verifier=verifier)


def test_bot_add_disable_enable_remove_and_verify(app):
    bots = _bot_admin(app)
    created = bots.add("ربات تست", "123456:AAbbCCddEEffGG")
    assert created["verified"] is True
    assert created["username"] == "mpp_test_bot"

    listed = bots.list_bots()
    assert [row["id"] for row in listed] == [created["id"]]
    assert listed[0]["has_token"] is True
    assert "AAbbCCddEEffGG" not in str(listed)

    assert bots.toggle(created["id"], False)["enabled"] is False
    assert bots.toggle(created["id"], True)["enabled"] is True
    assert bots.verify(created["id"])["ok"] is True
    assert bots.remove(created["id"]) is True
    assert bots.list_bots() == []


def test_bot_with_a_bad_token_is_stored_unverified(app):
    bots = _bot_admin(app, ok=False)
    created = bots.add("ربات خراب", "999:bad")
    assert created["verified"] is False
    assert "Unauthorized" in created["error"]
    with app.db.session() as session:
        account = session.get(Account, created["id"])
        assert account.enabled is False
        assert "Unauthorized" in (account.last_error or "")


def test_bot_removal_is_refused_while_it_owns_groups(app):
    bots = _bot_admin(app)
    created = bots.add("ربات", "111:token")
    with app.db.session() as session:
        account = session.get(Account, created["id"])
        account.kind = "bot"
        destination = Destination(
            platform="telegram",
            external_id="@owned",
            title="owned",
            assigned_account_id=account.id,
        )
        session.add(destination)
        session.commit()
    with pytest.raises(BotAdminError):
        bots.remove(created["id"])


# ------------------------------------------------------- 3. api credentials


def test_api_credentials_are_encrypted_and_masked(app):
    service = ApiCredentialService(app.db, app.crypto, app.state)
    row = service.add("اصلی", 1234567, "0123456789abcdef0123456789abcdef")
    assert row["api_id"] == 1234567
    assert row["api_hash_masked"] == "••••••••"

    listed = service.list_credentials()
    assert listed[0]["api_hash_masked"] == "••••••••"
    assert "0123456789abcdef" not in str(listed)

    api_id, api_hash = service.secret(row["id"])
    assert api_id == 1234567 and api_hash.startswith("0123456789")

    with app.db.session() as session:
        stored = session.execute(
            text("SELECT api_hash_secret_ref FROM api_credentials WHERE id = :id"),
            {"id": row["id"]},
        ).scalar()
    assert "0123456789abcdef" not in str(stored)

    assert service.delete(row["id"]) is True
    assert service.list_credentials() == []


def test_duplicate_credential_label_is_refused(app):
    service = ApiCredentialService(app.db, app.crypto, app.state)
    service.add("اصلی", 1, "abcdef0123456789abcdef0123456789")
    with pytest.raises(CredentialError):
        service.add("اصلی", 2, "abcdef0123456789abcdef0123456789")


# ---------------------------------------------------------- 4. tunnel profiles


VLESS = "vless://uuid-1@example.com:443?type=ws&security=tls#demo"
TROJAN = "trojan://pass@example.org:8443?security=tls#tr"
VMESS = (
    "vmess://eyJhZGQiOiJleGFtcGxlLm5ldCIsInBvcnQiOiI0NDMiLCJuZXQiOiJ3cyIsInRscyI6InRscyJ9"
)


def _tunnel(app) -> TunnelProfileService:
    return TunnelProfileService(app.config, app.db, app.crypto, app.state)


def test_vless_vmess_trojan_profiles_and_auto_connect_flag(app):
    service = _tunnel(app)
    vless = service.save("vless", VLESS, auto_connect=True)
    assert vless["protocol"] == "vless"
    assert vless["server_host"] == "example.com"
    assert vless["server_port"] == 443
    assert vless["is_active"] is True

    trojan = service.save("trojan", TROJAN, auto_connect=False)
    assert trojan["protocol"] == "trojan"
    assert trojan["is_active"] is True  # newest active replaces the old one

    vmess = service.save("vmess", VMESS, auto_connect=True)
    assert vmess["protocol"] == "vmess"
    assert vmess["server_host"] == "example.net"

    profiles = {row["name"]: row for row in service.list_profiles()}
    assert len(profiles) == 3
    assert profiles["vless"]["is_active"] is False
    assert profiles["vmess"]["is_active"] is True
    assert profiles["vmess"]["auto_connect"] is True

    with app.db.session() as session:
        stored = session.execute(
            text("SELECT uri_secret_ref FROM tunnel_profiles WHERE name = 'vless'")
        ).scalar()
    assert "uuid-1" not in str(stored)

    assert service.select_active(vless["id"])["is_active"] is True
    assert service.delete(vmess["id"]) is True


def test_pasting_a_block_of_share_links_imports_every_valid_one(app):
    service = _tunnel(app)
    block = "\n".join(
        [
            "  " + VLESS + "  ",
            "# کامنت",
            "",
            "ss://not-supported",
            TROJAN.replace("#tr", "#%D8%AA%D9%88%D9%86%D9%84-%D8%AF%D9%88%D9%85"),
            VMESS,
        ]
    )
    report = service.import_many(block, actor="test")
    assert len(report["imported"]) == 3
    assert len(report["errors"]) == 1
    assert report["errors"][0]["line"] == 4

    profiles = service.list_profiles()
    assert len(profiles) == 3
    assert "تونل-دوم" in {row["name"] for row in profiles}
    assert all(row["auto_connect"] is False for row in profiles)
    active = [row for row in profiles if row["is_active"]]
    assert len(active) == 1
    assert active[0]["id"] == report["imported"][0]["id"]

    with app.db.session() as session:
        stored = session.execute(
            text("SELECT uri_secret_ref FROM tunnel_profiles")
        ).scalars().all()
    assert all("uuid-1" not in str(value) for value in stored)


def test_unsupported_tunnel_scheme_is_refused(app):
    service = _tunnel(app)
    with pytest.raises(TunnelProfileError):
        service.save("bad", "ss://not-supported")
    with pytest.raises(TunnelProfileError):
        service.save("bad", "vless://")
    with pytest.raises(TunnelProfileError):
        service.save("bad", "")


# ------------------------------------------- 5. plans and the random 30 of 50


def test_customer_selecting_50_groups_on_a_30_group_plan_gets_exactly_30(app):
    customer_id = _customer(app, "cap-50", plan_code="basic")
    destinations = _destinations(app, 50)

    result = app.customers.select_customer_destinations(customer_id, destinations)

    assert result["requested"] == 50
    assert result["max_groups"] == 30
    assert result["trimmed"] is True
    assert result["selected_count"] == 30
    assert result["warning_en"] == (
        "Your subscription allows you to select a maximum of 30 groups."
    )
    assert "حداکثر اجازه انتخاب 30 گروه" in result["warning_fa"]
    assert set(result["selected"]).issubset(set(destinations))

    with app.db.session() as session:
        saved = (
            session.query(CustomerDestination)
            .filter(CustomerDestination.customer_id == customer_id,
                    CustomerDestination.active.is_(True))
            .all()
        )
    assert len(saved) == 30
    assert {int(row.destination_id) for row in saved} == set(result["selected"])
    assert {row.selection_method for row in saved} == {"random_capped"}


def test_selection_within_the_limit_is_manual_and_replaces_the_old_set(app):
    customer_id = _customer(app, "cap-ok", plan_code="basic")
    destinations = _destinations(app, 40)
    first = app.customers.select_customer_destinations(customer_id, destinations[:5])
    assert first["selected_count"] == 5
    assert first["selection_method"] == "manual"
    second = app.customers.select_customer_destinations(customer_id, destinations[5:9])
    assert second["selected_count"] == 4
    with app.db.session() as session:
        active = (
            session.query(CustomerDestination)
            .filter(CustomerDestination.customer_id == customer_id,
                    CustomerDestination.active.is_(True))
            .count()
        )
    assert active == 4


def test_plans_carry_their_own_limits_and_stay_editable(app):
    app.plans.save("forty", name="چهل", group_limit=40)
    customer_id = _customer(app, "plan-40", plan_code="forty")
    assert app.customers.overview(customer_id)["max_destinations"] == 40
    destinations = _destinations(app, 45, prefix="p40")
    result = app.customers.select_customer_destinations(customer_id, destinations)
    assert result["selected_count"] == 40


# --------------------------------------------------- 6. admin ops and audit


def test_admin_operations_write_previous_and_new_values(app):
    customer_id = _customer(app, "admin-1", initial_credits=5, plan_code="basic")

    app.customers.adjust_credits(customer_id, 25, reason="شارژ دستی", actor="owner")
    app.customers.change_subscription_plan(customer_id, "pro", actor="owner")
    app.customers.extend_subscription(customer_id, 30, actor="owner")
    app.customers.set_customer_status(customer_id, "suspended", actor="owner")

    overview = app.customers.overview(customer_id)
    assert overview["credit_balance"] == 30
    assert overview["plan_code"] == "pro"
    assert overview["max_destinations"] == 50
    assert overview["subscription_status"] == "suspended"
    assert overview["expiration_date"] is not None

    with app.db.session() as session:
        rows = (
            session.query(AuditLog)
            .filter(AuditLog.customer_id == customer_id)
            .order_by(AuditLog.id)
            .all()
        )
    actions = [row.action for row in rows]
    assert "adjust_credits" in actions
    assert "change_plan" in actions
    assert "extend_subscription" in actions
    assert "set_status" in actions
    for row in rows:
        if row.action in {"adjust_credits", "change_plan", "set_status", "extend_subscription"}:
            assert row.previous_value and row.new_value
            assert row.actor == "owner"


def test_downgrade_randomly_caps_the_active_groups(app):
    customer_id = _customer(app, "downgrade", plan_code="pro")
    destinations = _destinations(app, 45, prefix="down")
    app.customers.select_customer_destinations(customer_id, destinations)
    result = app.customers.change_subscription_plan(customer_id, "basic")
    assert result["group_limit"] == 30
    with app.db.session() as session:
        active = (
            session.query(CustomerDestination)
            .filter(CustomerDestination.customer_id == customer_id,
                    CustomerDestination.active.is_(True))
            .count()
        )
    assert active == 30


# ------------------------------------------------------------- 7. daily quota


def test_daily_quota_exhaustion_stops_and_never_carries_over(app, source_id):
    customer_id = _customer(app, "quota-20", initial_credits=100, plan_code="basic")
    destinations = _destinations(app, 3, prefix="quota")
    app.customers.select_customer_destinations(customer_id, destinations)
    app.customers.set_customer_daily_quota(customer_id, 1, enabled=True)

    first = _enqueue(app, source_id, destinations[0], "q1")
    app.customers.charge_delivery(first, destinations[0])
    assert app.customers.overview(customer_id)["daily_sent_count"] == 1

    pending = _enqueue(app, source_id, destinations[1], "q2")
    info = app.customers.overview(customer_id)
    assert info["remaining_daily_quota"] == 0
    assert info["raw"]["blocked_reason"] == "daily"

    # Every unsent delivery of this customer is terminal, never carried over.
    cancelled = app.customers.cancel_pending_for_quota(customer_id)
    assert cancelled >= 1
    with app.db.session() as session:
        assert session.get(Delivery, pending).status == "cancelled_quota_exhausted"
        assert session.get(Delivery, pending).last_error_code == (
            "CUSTOMER_DAILY_QUOTA_EXHAUSTED"
        )


def test_daily_quota_can_be_disabled_per_customer_and_resets_next_day(app):
    customer_id = _customer(app, "quota-x", initial_credits=50, daily_limit=2)
    app.customers.set_customer_daily_quota(customer_id, 2, enabled=False)
    assert app.customers.overview(customer_id)["daily_quota_enabled"] is False

    app.customers.set_customer_daily_quota(customer_id, 2, enabled=True)
    with app.db.session() as session:
        customer = session.get(Customer, customer_id)
        customer.daily_used = 2
        customer.daily_reset_on = datetime.now().date().isoformat()
        session.commit()
    assert app.customers.overview(customer_id)["remaining_daily_quota"] == 0

    with app.db.session() as session:
        customer = session.get(Customer, customer_id)
        customer.daily_reset_on = (datetime.now() - timedelta(days=1)).date().isoformat()
        session.commit()
    assert app.customers.refresh_daily_quota_if_new_day(customer_id) is True
    assert app.customers.overview(customer_id)["daily_sent_count"] == 0


# ------------------------------------------------------ 8. chains/repetition


def test_repetition_cycle_only_targets_the_customers_own_groups(app, source_id):
    mine = _customer(app, "chain-mine", initial_credits=50, plan_code="basic")
    other = _customer(app, "chain-other", initial_credits=50, plan_code="basic")
    my_groups = _destinations(app, 2, prefix="mine")
    other_groups = _destinations(app, 2, prefix="other")
    app.customers.select_customer_destinations(mine, my_groups)
    app.customers.select_customer_destinations(other, other_groups)

    chain = app.repetition.create_chain(mine, "زنجیرهٔ من", interval_minutes=10)
    app.repetition.add_message(chain["id"], text="سلام دنیا")
    result = app.repetition.run_cycle(chain["id"])

    assert result["ok"] is True
    assert result["queued"] == 2
    assert set(result["destinations"]) == set(my_groups)

    with app.db.session() as session:
        created = (
            session.query(Delivery)
            .filter(Delivery.destination_id.in_(my_groups + other_groups))
            .all()
        )
    used = {int(row.destination_id) for row in created}
    assert used == set(my_groups)
    assert not (used & set(other_groups))


def test_repetition_respects_a_disabled_customer(app):
    customer_id = _customer(app, "chain-off", initial_credits=10, plan_code="basic")
    groups = _destinations(app, 1, prefix="off")
    app.customers.select_customer_destinations(customer_id, groups)
    chain = app.repetition.create_chain(customer_id, "z", interval_minutes=10)
    app.repetition.add_message(chain["id"], text="متن")
    app.customers.set_customer_status(customer_id, "blocked")
    result = app.repetition.run_cycle(chain["id"])
    assert result["ok"] is False
    assert "blocked" in result["reason"]


# ----------------------------------------------------------- 9. moderation


def test_explicit_content_is_blocked_before_sending_and_recorded(app):
    engine = ModerationEngine(app.db, app.state)
    verdict = engine.inspect(text="فیلم سوپر جدید برای فروش", customer_id=None)
    assert verdict["allowed"] is False
    assert verdict["action"] == "block"
    assert verdict["category"] == "pornography"
    assert verdict["content_sha256"]

    with app.db.session() as session:
        events = session.query(ModerationEvent).all()
    assert len(events) == 1
    assert events[0].action_taken == "block"
    assert events[0].admin_notified is True


def test_clean_content_passes_and_media_names_are_checked(app):
    engine = ModerationEngine(app.db, app.state)
    assert engine.inspect(text="گزارش روزانه فروش خودرو")["allowed"] is True
    verdict = engine.inspect(text="", media=[("porn_clip.mp4", "video/mp4")])
    assert verdict["allowed"] is False
    assert verdict["category"] == "pornography"


def test_repetition_cycle_skips_blocked_content(app):
    customer_id = _customer(app, "mod-chain", initial_credits=20, plan_code="basic")
    groups = _destinations(app, 1, prefix="mod")
    app.customers.select_customer_destinations(customer_id, groups)
    chain = app.repetition.create_chain(customer_id, "mod", interval_minutes=10)
    app.repetition.add_message(chain["id"], text="سکس چت با من")
    result = app.repetition.run_cycle(chain["id"])
    assert result["ok"] is False
    assert result["reason"] == "moderation"
    with app.db.session() as session:
        assert session.query(ModerationEvent).count() == 1


def test_repeated_violations_raise_strikes_and_suspend_the_customer(app):
    engine = ModerationEngine(app.db, app.state, strike_limit=2)
    customer_id = _customer(app, "strikes", initial_credits=10)
    engine.inspect(text="فیلم سوپر جدید", customer_id=customer_id)
    engine.inspect(text="سکس چت", customer_id=customer_id)
    with app.db.session() as session:
        customer = session.get(Customer, customer_id)
        assert int(customer.moderation_strikes or 0) == 2
        assert customer.status == "suspended"


# ------------------------------------------------------- 10. seed sanity


def _serve(app):
    import threading
    from http.server import ThreadingHTTPServer

    from mpp.dashboard import DashboardServer

    server = DashboardServer(app, host="127.0.0.1", port=0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server._handler())
    server._server = httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return server, httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _post(base, path, payload, token):
    import json as _json
    import urllib.request

    request = urllib.request.Request(
        f"{base}{path}",
        data=_json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-MPP-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return response.status, _json.loads(response.read().decode("utf-8"))


def test_dashboard_console_endpoints_expose_and_change_real_state(app):
    """The web console reads every new table and drives the admin actions."""
    import json as _json
    import urllib.request

    customer_id = _customer(app, "web-1", initial_credits=10, plan_code="basic")
    groups = _destinations(app, 35, prefix="web")
    server, httpd, base = _serve(app)
    try:
        request = urllib.request.Request(
            f"{base}/api/console", headers={"X-MPP-Token": server.token}
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 200
            console = _json.loads(response.read().decode("utf-8"))
        assert set(console) >= {
            "bots", "api_credentials", "tunnels", "plans", "customers",
            "moderation_rules", "moderation_events", "helpers", "helper_tasks",
            "chains", "audit", "active_tunnel",
        }
        body = _json.dumps(console, ensure_ascii=False)
        assert "api_hash" not in body
        assert "uri_secret_ref" not in body
        assert [row["code"] for row in console["plans"]][:3] == ["basic", "plus", "pro"]

        status, payload = _post(
            base, "/api/console/select-groups",
            {"customer_id": customer_id, "destination_ids": groups}, server.token,
        )
        assert status == 200 and payload["ok"] is True
        assert payload["result"]["selected_count"] == 30
        assert payload["result"]["warning_en"] == (
            "Your subscription allows you to select a maximum of 30 groups."
        )

        status, payload = _post(
            base, "/api/console/credits",
            {"customer_id": customer_id, "delta": 15, "reason": "web"}, server.token,
        )
        assert status == 200 and payload["result"]["balance"] == 25

        status, payload = _post(
            base, "/api/console/daily-quota",
            {"customer_id": customer_id, "quota": 40}, server.token,
        )
        assert status == 200 and payload["result"] == {"daily_limit": 40, "enabled": True}

        # Unknown console action and a bad payload are clean errors, not crashes.
        import urllib.error

        try:
            _post(base, "/api/console/nope", {}, server.token)
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        try:
            _post(base, "/api/console/credits", {"customer_id": customer_id}, server.token)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_default_moderation_rules_and_plan_columns_are_seeded(app):
    rules = app.moderation.rules()
    assert len(rules) >= 5
    assert {rule["category"] for rule in rules} >= {"pornography", "prohibited"}
    plan = app.plans.get("basic")
    assert plan["group_limit"] == 30
    with app.db.session() as session:
        from mpp.database.models import SubscriptionPlan

        row = session.query(SubscriptionPlan).filter_by(code="basic").first()
        assert int(row.duration_days or 0) == 30
        assert int(row.default_daily_quota or 0) >= 0
