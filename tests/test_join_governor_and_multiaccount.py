from __future__ import annotations

import asyncio
import dataclasses

from mpp.admin import AdminBot
from mpp.collectors import group_raw_messages
from mpp.contacts import ContactManager, export_xlsx
from mpp.database import Account, Delivery, Destination
from tests.conftest import ingest, make_delivery


def test_join_governor_rate_limit_and_safe_leave(app, source_id):
    msg_id = ingest(
        app, source_id, text="join https://t.me/+Alpha1 and https://t.me/+Beta2 and https://t.me/+Manual3", suffix="jg1"
    ).message_id
    link_ids = app.links.ingest_message(
        msg_id, "join https://t.me/+Alpha1 and https://t.me/+Beta2 and https://t.me/+Manual3"
    )
    assert len(link_ids) == 3

    with app.db.session() as session:
        acc1 = session.query(Account).first().id
        acc2 = Account(platform="mock", label="second-acc", kind="bot")
        session.add(acc2)
        session.commit()
        acc2_id = acc2.id

    # Cannot system-join without PM approval
    denied = app.join_governor.record_system_join(link_ids[0], acc1)
    assert denied.allowed is False
    assert denied.code == "PM_APPROVAL_REQUIRED"

    # Approve both links; first join succeeds, second join within 20m is rate-limited
    app.links.approve(link_ids[0])
    app.links.approve(link_ids[1])
    ok1 = app.join_governor.record_system_join(link_ids[0], acc1)
    assert ok1.allowed is True

    limited = app.join_governor.record_system_join(link_ids[1], acc1)
    assert limited.allowed is False
    assert limited.code == "JOIN_RATE_LIMITED"
    assert limited.wait_seconds > 0

    # A second account has its own independent 20-minute quota
    ok2 = app.join_governor.record_system_join(link_ids[1], acc2_id)
    assert ok2.allowed is True

    # Pre-existing / manual memberships can NEVER be left by the system
    app.links.record_manual_join(link_ids[2], acc1)
    can_leave_manual, code_manual = app.join_governor.can_leave(link_ids[2])
    assert can_leave_manual is False
    assert code_manual == "PREEXISTING_MEMBERSHIP_PROTECTED"
    assert app.join_governor.record_system_leave(link_ids[2], acc1)[0] is False

    # System-joined group CAN be left cleanly
    left_ok, left_code = app.join_governor.record_system_leave(link_ids[0], acc1)
    assert left_ok is True
    assert left_code == "LEFT"


def test_promotion_requires_pm_approval_and_api_permission(app, source_id):
    msg_id = ingest(app, source_id, text="https://t.me/+Promo1", suffix="pr1").message_id
    link_id = app.links.ingest_message(msg_id, "https://t.me/+Promo1")[0]
    with app.db.session() as session:
        acc_id = session.query(Account).first().id

    # Without PM approval -> rejected
    res_no_pm = asyncio.run(
        app.join_governor.promote_to_destination(
            link_id,
            platform="mock",
            external_id="@promo-chan",
            assigned_account_id=acc_id,
            approved_by_pm=False,
            adapter=app.adapters["mock"],
        )
    )
    assert res_no_pm.ok is False
    assert res_no_pm.code == "PM_APPROVAL_REQUIRED"

    # Unknown API permission != allowed -> created disabled
    res_unknown = asyncio.run(
        app.join_governor.promote_to_destination(
            link_id,
            platform="mock",
            external_id="@promo-chan:unknown",
            assigned_account_id=acc_id,
            approved_by_pm=True,
            adapter=app.adapters["mock"],
        )
    )
    assert res_unknown.ok is False
    assert res_unknown.enabled is False
    assert res_unknown.code == "PERMISSION_UNKNOWN"

    # Permitted via API fields -> enabled
    res_ok = asyncio.run(
        app.join_governor.promote_to_destination(
            link_id,
            platform="mock",
            external_id="@promo-chan-ok",
            assigned_account_id=acc_id,
            approved_by_pm=True,
            adapter=app.adapters["mock"],
        )
    )
    assert res_ok.ok is True
    assert res_ok.enabled is True


def test_per_account_encrypted_bot_tokens_dispatch_independently(config, source_id, monkeypatch):
    from mpp.app import App

    cfg = dataclasses.replace(
        config,
        telegram=dataclasses.replace(config.telegram, bot_enabled=True),
    )
    local_app = App(cfg, configure_logs=False)
    local_app.init_defaults()
    try:
        with local_app.db.session() as session:
            session.query(Account).first()  # ensure db active
            acc_a = Account(platform="telegram", label="bot-a", kind="bot")
            acc_b = Account(platform="telegram", label="bot-b", kind="bot")
            session.add_all([acc_a, acc_b])
            session.flush()
            dest_a = Destination(
                platform="telegram", external_id="@chan_a", title="A",
                kind="channel", assigned_account_id=acc_a.id, enabled=True,
            )
            dest_b = Destination(
                platform="telegram", external_id="@chan_b", title="B",
                kind="channel", assigned_account_id=acc_b.id, enabled=True,
            )
            session.add_all([dest_a, dest_b])
            session.commit()
            acc_a_id, acc_b_id = acc_a.id, acc_b.id
            _dest_a_id, _dest_b_id = dest_a.id, dest_b.id

        local_app.credentials.set_bot_token(acc_a_id, "bot_a", "TOKEN_AAA_SECRET")
        local_app.credentials.set_bot_token(acc_b_id, "bot_b", "TOKEN_BBB_SECRET")

        adapter_a = local_app.delivery._adapter_for("telegram", "bot", acc_a_id)
        adapter_b = local_app.delivery._adapter_for("telegram", "bot", acc_b_id)
        assert adapter_a is not adapter_b
        assert adapter_a.token == "TOKEN_AAA_SECRET"
        assert adapter_b.token == "TOKEN_BBB_SECRET"
    finally:
        local_app.close()


def test_group_raw_messages_merges_telegram_albums_without_editing_caption():
    exact_caption = "متن دقیق فارسی بدون هیچ تغییر!\nخط دوم 🎯"
    merged = group_raw_messages([
        {"id": 51, "grouped_id": 999, "text": "", "media": ["m2"]},
        {"id": 50, "grouped_id": 999, "text": exact_caption, "media": ["m1"]},
        {"id": 52, "grouped_id": None, "text": "تکی", "media": []},
    ])
    assert len(merged) == 2
    assert merged[0]["id"] == "51"
    assert merged[0]["text"] == exact_caption
    assert merged[0]["media"] == ["m1", "m2"]
    assert merged[1]["id"] == "52"


def test_graceful_drain_waits_for_inflight_delivery(app, source_id, monkeypatch):
    make_delivery(app, source_id, suffix="drain1")
    # Put delivery back to pending so scheduler claims it
    with app.db.session() as session:
        d = session.query(Delivery).first()
        d.status = "pending"
        session.commit()

    orig_send = app.adapters["mock"].send

    async def slow_send(req):
        await asyncio.sleep(0.08)
        return await orig_send(req)

    monkeypatch.setattr(app.adapters["mock"], "send", slow_send)

    async def wait_for_inflight(timeout: float = 2.0) -> bool:
        # The tick does real DB work in worker threads, so poll instead of
        # trusting a fixed sleep (avoids a load-dependent flaky assertion).
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while app.scheduler.inflight_count == 0:
            if loop.time() > deadline:
                return False
            await asyncio.sleep(0.005)
        return True

    async def run_and_drain():
        tick_task = asyncio.create_task(app.scheduler.run_tick())
        assert await wait_for_inflight(), "scheduler never claimed the delivery"
        assert app.scheduler.inflight_count == 1
        summary = await app.scheduler.graceful_window_drain("window_closed")
        await tick_task
        return summary

    summary = asyncio.run(run_and_drain())
    assert summary["timed_out"] is False
    assert summary["inflight_remaining"] == 0
    with app.db.session() as session:
        assert session.query(Delivery).first().status == "published"


def test_unknown_result_manager_resolution_and_admin_bot_buttons(app, source_id, monkeypatch):
    claimed = make_delivery(app, source_id, suffix="unk1")

    async def explode(req):
        raise RuntimeError("socket dropped after write")

    monkeypatch.setattr(app.adapters["mock"], "send", explode)
    assert asyncio.run(app.delivery.process(claimed)) == "unknown_result"
    assert len(app.unknown_rows()) == 1

    bot = AdminBot("token", [42], app)
    answered: list[str] = []
    sent: list[tuple[str, object]] = []

    async def fake_answer(cb_id, text):
        answered.append(text)

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        sent.append((text, reply_markup))

    bot._answer = fake_answer  # type: ignore[method-assign]
    bot.send = fake_send  # type: ignore[method-assign]

    asyncio.run(
        bot.handle_update({"message": {"chat": {"id": 42}, "from": {"id": 42}, "text": "/unknown"}})
    )
    assert sent[-1][1] is not None

    asyncio.run(
        bot.handle_update(
            {
                "callback_query": {
                    "id": "cb-u1",
                    "from": {"id": 42},
                    "message": {"chat": {"id": 42}},
                    "data": f"unk_sent:{claimed.delivery_id}",
                }
            }
        )
    )
    with app.db.session() as session:
        row = session.get(Delivery, claimed.delivery_id)
        assert row.status == "published"
        assert row.remote_id == "confirmed-by-manager"


def test_xlsx_export_formats_phones_as_text_and_filters_dnt(app, tmp_path):
    mgr = ContactManager(app.db)
    mgr.add("=Evil()", "+989121112233", tags=["vip"], dnt=False)
    mgr.add("DoNotCall", "+989129998877", tags=["blocked"], dnt=True)

    xlsx_all = tmp_path / "all.xlsx"
    xlsx_safe = tmp_path / "safe.xlsx"
    assert export_xlsx(mgr.list(), xlsx_all) == 2
    assert export_xlsx(mgr.list(exclude_dnt=True), xlsx_safe, exclude_dnt=True) == 1

    from openpyxl import load_workbook

    wb = load_workbook(xlsx_all)
    ws = wb.active
    assert ws.cell(row=2, column=2).value == "'=Evil()"
    phone_cell = ws.cell(row=2, column=3)
    assert phone_cell.value == "989121112233"
    assert phone_cell.number_format == "@"


def test_300_destination_scale_simulation_and_executive_report(app, tmp_path):
    summary = asyncio.run(
        app.simulate_scale(accounts=4, destinations=300, messages=2)
    )
    assert summary["destinations_seeded"] == 300
    assert summary["processed_deliveries"] >= 600
    assert summary["queue"]["pending"] == 0

    report_path = app.export_executive_report(tmp_path / "executive.html")
    assert report_path.exists()
    html = report_path.read_text(encoding="utf-8")
    assert "گزارش اجرایی MultiPlatformPublisher v3" in html
    assert "Strict Fixed Mapping" in html
