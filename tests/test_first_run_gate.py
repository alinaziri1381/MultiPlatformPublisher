from __future__ import annotations

import asyncio
import dataclasses

from mpp.app import App
from mpp.config import DatabaseConfig
from mpp.core import IncomingMessage, Route
from mpp.database import Account, Delivery
from mpp.database.clock import utcnow
from mpp.network import KillSwitch
from mpp.platforms import MockAdapter


def _real_config(config, tmp_path):
    data = tmp_path / "real-data"
    return dataclasses.replace(
        config,
        root=tmp_path,
        data_dir=data,
        db=DatabaseConfig(url=f"sqlite:///{(data / 'mpp.db').as_posix()}"),
        security=dataclasses.replace(
            config.security, master_key_path=data / "keys" / "master.key"
        ),
        backup=dataclasses.replace(config.backup, dir=data / "backups"),
        logging=dataclasses.replace(config.logging, dir=tmp_path / "real-logs"),
        mock_mode=False,
    )


def test_first_real_run_requires_manager_approval(config, tmp_path):
    app = App(_real_config(config, tmp_path), configure_logs=False)
    try:
        app.kill_switch = KillSwitch(None)  # offline test: no route probing
        # Real mode builds no mock adapter; inject one to observe the send.
        app.adapters["mock"] = MockAdapter(config.mock)
        app.init_defaults()
        source_id, _ = app.create_source("@source-channel", platform="mock")
        with app.db.session() as session:
            account = Account(platform="mock", label="real-account", kind="bot")
            session.add(account)
            session.commit()
            account_id = account.id
        destination_id, _ = app.create_destination(
            "@dest-group", account_id, platform="mock"
        )
        ingested = app.content.ingest(
            IncomingMessage(
                source_id=source_id,
                source_message_id="1",
                date=utcnow(),
                text="سلام",
                media=[],
                raw={},
            )
        )
        app.queue.enqueue(ingested.message_id, [Route(destination_id, "channel_post")])

        assert app.is_first_run_armed() is False
        assert asyncio.run(app.scheduler.run_tick()) == 0
        assert any(a["code"] == "FIRST_RUN_NOT_ARMED" for a in app.check_alerts())

        app.arm_first_run()
        assert app.is_first_run_armed() is True
        assert not any(a["code"] == "FIRST_RUN_NOT_ARMED" for a in app.check_alerts())
        # P0-2: the persisted arm alone is NOT enough — a restart must never
        # re-open the wire without an explicit per-process confirmation.
        assert asyncio.run(app.scheduler.run_tick()) == 0
        with app.db.session() as session:
            assert session.query(Delivery).first().status == "pending"

        app.live_confirmed = True
        assert asyncio.run(app.scheduler.run_tick()) == 1
        with app.db.session() as session:
            assert session.query(Delivery).first().status == "published"
    finally:
        app.close()


def test_preview_pending_lists_forwards_without_sending(app, source_id):
    from mpp.database import Destination
    from tests.conftest import ingest

    with app.db.session() as session:
        destination_id = session.query(Destination).first().id
    ingested = ingest(app, source_id, suffix="preview1")
    app.queue.enqueue(ingested.message_id, [Route(destination_id, "channel_post")])

    rows = app.preview_pending()
    assert rows[-1]["message_id"] == ingested.message_id
    assert rows[-1]["pending_deliveries"] == 1
    assert rows[-1]["destinations"][0]["forward_block"] is None
    assert rows[-1]["destinations"][0]["mode"] == "forward"
    with app.db.session() as session:
        assert session.query(Delivery).filter(Delivery.status == "pending").count() == 1
