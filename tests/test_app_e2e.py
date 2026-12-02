from __future__ import annotations

import asyncio
from pathlib import Path

from mpp.app import App, restore_backup
from mpp.database import Delivery
from tests.conftest import make_delivery


def test_demo_end_to_end(app):
    rows = asyncio.run(app.run_demo(count=2, with_image=True))
    assert len(rows) == 2
    assert all(row["status"] == "published" for row in rows)
    assert all(row["remote_id"] for row in rows)


def test_doctor_reports_wal(app):
    report = app.doctor()
    assert report["journal_mode"] == "wal"
    assert report["foreign_keys"] == 1
    assert report["adapters"]["mock"] is True


def test_bot_token_is_encrypted_at_rest(app):
    app.credentials.set_bot_token(1, "main-bot", "123456:AAFF-fake-token-value-1234567890")
    assert app.credentials.get_bot_token(1) == "123456:AAFF-fake-token-value-1234567890"
    assert app.credentials.get_any_bot_token()[1].startswith("123456:")

    from mpp.database import Bot

    with app.db.session() as session:
        bot = session.query(Bot).filter(Bot.account_id == 1).first()
        assert b"fake-token" not in bytes(bot.token_ciphertext)


def test_approve_moves_review_back_to_queue(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@mock-channel:denied", suffix="e1"
    )
    asyncio.run(app.delivery.process(claimed))
    assert app.approve_delivery(claimed.delivery_id, approve=True) is True
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.status == "pending"


def test_backup_and_restore_boots_in_global_stop(app, config):
    asyncio.run(app.run_demo(count=1))
    record = app.create_backup()
    assert Path(record["path"]).exists()

    result = restore_backup(config, Path(record["path"]))
    assert result["global_stop"] is True

    fresh = App(config, configure_logs=False)
    try:
        assert fresh.state.is_global_stop() is True
        stats = fresh.queue.stats()
        assert stats["by_status"].get("published", 0) >= 1
    finally:
        fresh.close()


def test_sleep_prevention_helpers_are_safe(app):
    from mpp.network.power import allow_sleep, prevent_sleep

    result = prevent_sleep()
    allow_sleep()
    assert isinstance(result, bool)
