"""Bot API collector: phone filter, albums, dedupe, restart and routing.

All tests are offline. The collector is fed the same JSON objects Telegram sends
to `getUpdates`; no Bot API request and no publish is performed.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import ClassVar

from mpp.collectors import TelegramBotCollector
from mpp.config import TelegramConfig
from mpp.database import (
    Account,
    Delivery,
    Destination,
    Message,
    PublicationJob,
    Source,
    TelegramUpdate,
)

PHONE = "\U0001F4DE"


def _setup(app, *, source_external="@sourcech", destinations=1, permission="permitted"):
    with app.db.session() as session:
        # Keep routing deterministic: the fixture's mock topology is unrelated.
        session.query(Destination).filter(Destination.platform == "mock").delete()
        source = Source(
            platform="telegram",
            external_id=source_external,
            title="source",
            permission_status=permission,
            enabled=True,
        )
        account = Account(
            platform="telegram", label="manager-bot", kind="bot",
            status="active", enabled=True,
        )
        session.add_all([source, account])
        session.flush()
        destination_ids = []
        for index in range(destinations):
            destination = Destination(
                platform="telegram",
                external_id=f"@dest-{index + 1}",
                title=f"dest {index + 1}",
                kind="group",
                assigned_account_id=account.id,
                enabled=True,
            )
            session.add(destination)
            session.flush()
            destination_ids.append(destination.id)
        session.commit()
        return source.id, account.id, destination_ids


def _post(update_id, message_id, *, text="", caption="", group=None, chat_id=-100123456,
          username="sourcech"):
    return {
        "update_id": update_id,
        "channel_post": {
            "message_id": message_id,
            "date": 1760000000,
            "chat": {"id": chat_id, "username": username, "type": "channel"},
            "text": text,
            "caption": caption,
            "media_group_id": group,
        },
    }


def _collector(app, debounce=0.0):
    return TelegramBotCollector(app, debounce_seconds=debounce)


def _counts(app):
    with app.db.session() as session:
        return {
            "messages": session.query(Message).count(),
            "jobs": session.query(PublicationJob).count(),
            "deliveries": session.query(Delivery).count(),
            "updates": session.query(TelegramUpdate).count(),
        }


def test_phone_in_text_is_enqueued_and_content_is_untouched(app):
    source_id, _account, _dests = _setup(app)
    collector = _collector(app)
    text = f"تماس با ما {PHONE} برای مشاوره"
    assert collector.record_update(_post(1, 10, text=text)) is True
    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        message = session.query(Message).filter(Message.source_id == source_id).one()
        assert message.text == text
        assert message.source_message_id == "10"
        assert json.loads(message.raw_json)["ids"] == [10]
        row = session.query(TelegramUpdate).one()
        assert row.status == "enqueued"
    assert _counts(app)["deliveries"] == 1


def test_phone_anywhere_in_photo_caption_is_enqueued(app):
    _source, _account, _dests = _setup(app)
    collector = _collector(app)
    caption = f"عکس محصول\n{PHONE}\nلینک: https://example.com"
    collector.record_update(_post(2, 11, caption=caption))
    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        message = session.query(Message).one()
        assert message.text == caption


def test_post_without_phone_is_ignored_and_kept_for_audit(app):
    _setup(app)
    collector = _collector(app)
    collector.record_update(_post(3, 12, text="بدون شماره تماس"))
    assert collector.process_pending(force=True) == 0
    assert _counts(app)["messages"] == 0
    with app.db.session() as session:
        row = session.query(TelegramUpdate).one()
        assert row.status == "ignored"
        assert row.reason == "NO_PHONE_EMOJI"


def test_phone_with_link_and_media_fields_is_eligible(app):
    _setup(app)
    collector = _collector(app)
    post = _post(4, 13, caption=f"PDF {PHONE}")
    post["channel_post"]["document"] = {"file_id": "abc", "file_name": "a.pdf"}
    collector.record_update(post)
    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        message = session.query(Message).one()
        assert "a.pdf" not in message.text  # content is not rebuilt by us
        assert PHONE in message.text


def test_album_parts_become_one_forwardable_message(app):
    _setup(app, destinations=2)
    collector = _collector(app)
    collector.record_update(_post(5, 20, group="album-1", caption=f"آلبوم {PHONE}"))
    collector.record_update(_post(6, 21, group="album-1"))
    collector.record_update(_post(7, 22, group="album-1"))
    assert collector.process_pending(force=True) == 1

    with app.db.session() as session:
        assert session.query(Message).count() == 1
        message = session.query(Message).one()
        assert json.loads(message.raw_json)["ids"] == [20, 21, 22]
        assert message.source_message_id == "22"
        assert session.query(TelegramUpdate).filter(
            TelegramUpdate.status == "enqueued"
        ).count() == 3
    assert _counts(app)["deliveries"] == 2


def test_album_without_phone_is_ignored_as_a_unit(app):
    _setup(app)
    collector = _collector(app)
    collector.record_update(_post(8, 30, group="album-2", caption="بدون تماس"))
    collector.record_update(_post(9, 31, group="album-2"))
    assert collector.process_pending(force=True) == 0
    assert _counts(app)["messages"] == 0
    with app.db.session() as session:
        assert session.query(TelegramUpdate).filter(
            TelegramUpdate.status == "ignored"
        ).count() == 2


def test_duplicate_update_id_never_creates_a_second_post(app):
    _setup(app)
    collector = _collector(app)
    update = _post(10, 40, text=f"{PHONE} یک بار")
    assert collector.record_update(update) is True
    assert collector.record_update(update) is False
    assert collector.process_pending(force=True) == 1
    assert collector.record_update(update) is False
    assert _counts(app)["messages"] == 1
    assert _counts(app)["updates"] == 1


def test_multiple_enabled_destinations_receive_one_delivery_each(app):
    _setup(app, destinations=3)
    collector = _collector(app)
    collector.record_update(_post(11, 41, text=f"{PHONE} همه"))

    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        statuses = [row[0] for row in session.query(Destination.external_id).all()]
        assert sorted(statuses) == ["@dest-1", "@dest-2", "@dest-3"]
        assert session.query(Delivery).filter(Delivery.status == "pending").count() == 3


def test_unknown_source_and_denied_source_are_not_ingested(app):
    _source, _account, _dests = _setup(app, permission="denied")
    collector = _collector(app)
    collector.record_update(_post(12, 50, text=f"{PHONE} denied"))
    collector.record_update(_post(
        13, 51, text=f"{PHONE} unknown", username="not-configured", chat_id=-1009
    ))
    assert collector.process_pending(force=True) == 0
    assert _counts(app)["messages"] == 0
    with app.db.session() as session:
        reasons = {row.reason for row in session.query(TelegramUpdate).all()}
    assert reasons == {"SOURCE_DENIED", "UNKNOWN_SOURCE"}


def test_pending_updates_survive_a_restart(app):
    source_id, _account, _dests = _setup(app)
    collector = _collector(app)
    collector.record_update(_post(14, 60, text=f"{PHONE} restart"))

    # Simulate a new process: the durable row is still pending and is processed.
    fresh = TelegramBotCollector(app, debounce_seconds=0.0)
    assert fresh.process_pending(force=True) == 1
    with app.db.session() as session:
        message = session.query(Message).filter(Message.source_id == source_id).one()
        assert message.source_message_id == "60"


def test_phone_emoji_in_caption_has_priority_over_empty_text(app):
    _setup(app)
    collector = _collector(app)
    post = _post(15, 61, text="")
    post["channel_post"]["caption"] = f"کپشن {PHONE}"
    collector.record_update(post)
    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        assert session.query(Message).one().text == f"کپشن {PHONE}"


def test_bot_poller_anchors_first_run_and_persists_offset(app):
    from mpp.collectors.telegram_updates import BotUpdatePoller

    cfg = dataclasses.replace(
        app.config,
        telegram=TelegramConfig(bot_enabled=True, bot_token="123:token"),
    )
    app.config = cfg
    app.bot_poller = BotUpdatePoller(app)

    class FakeAdapter:
        enabled = True
        calls: ClassVar[list] = []

        async def get_updates(self, **kwargs):
            self.calls.append(kwargs)
            return {"ok": True, "result": [{"update_id": 900}]}

    app.bot_poller.adapter = FakeAdapter()
    assert asyncio.run(app.bot_poller._bootstrap_offset()) == 901
    assert app.bot_poller._get_setting("telegram_update_offset") == 901


def test_poller_persists_channel_post_then_collector_enqueues_it(app):
    from mpp.collectors.telegram_updates import BotUpdatePoller

    _setup(app)
    app.config = dataclasses.replace(
        app.config,
        telegram=TelegramConfig(bot_enabled=True, bot_token="123:token"),
    )
    app.bot_poller = BotUpdatePoller(app)
    app.bot_poller._set_setting("telegram_update_offset", 1)
    update = _post(2, 80, text=f"{PHONE} از polling")

    class FakeAdapter:
        enabled = True

        async def get_updates(self, **kwargs):
            assert kwargs["offset"] == 1
            return {"ok": True, "result": [update]}

    app.bot_poller.adapter = FakeAdapter()
    assert asyncio.run(app.bot_poller.poll_once(timeout=0)) == 1
    assert app.bot_poller._get_setting("telegram_update_offset") == 3
    assert app.bot_collector.process_pending(force=True) == 1
    assert _counts(app)["messages"] == 1


def test_app_wires_one_bot_for_collector_and_admin(config):
    from mpp.app import App

    cfg = dataclasses.replace(
        config,
        telegram=TelegramConfig(
            bot_enabled=True, bot_token="123:token", admin_ids=[1]
        ),
    )
    runtime = App(cfg, configure_logs=False)
    try:
        assert runtime.bot_collector is not None
        assert runtime.bot_poller is not None
        assert runtime.bot_poller.adapter is runtime.adapters["telegram:bot"]
        assert runtime.admin_bot is not None
    finally:
        runtime.close()


def test_the_manager_bot_label_can_be_its_telegram_username(app):
    """The manager bot is @alinaziribot; "manager-bot" was only setup label."""
    with app.db.session() as session:
        session.query(Account).filter(Account.platform == "telegram").delete()
        session.add(
            Account(
                platform="telegram", label="alinaziribot", kind="bot",
                status="active", enabled=True,
            )
        )
        session.commit()
        account_id = int(
            session.query(Account).filter(Account.label == "alinaziribot").one().id
        )

    assert set(app.manager_bot_labels()) == {"manager-bot", "alinaziribot"}
    assert app.manager_bot_account_id() == account_id


def test_protected_content_is_flagged_without_claiming_it_can_be_forwarded(app):
    _setup(app)
    collector = _collector(app)
    post = _post(16, 70, text=f"{PHONE} protected")
    post["channel_post"]["has_protected_content"] = True
    collector.record_update(post)
    assert collector.process_pending(force=True) == 1
    with app.db.session() as session:
        raw = json.loads(session.query(Message).one().raw_json)
    assert raw["has_protected_content"] is True
