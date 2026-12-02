from __future__ import annotations

from mpp.collectors.telegram_updates import BotUpdatePoller
from mpp.database import Account, Destination, Setting


def test_bot_joined_chat_becomes_its_destination(app):
    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        destination = Destination(
            platform="mock",
            external_id="-100777",
            title="گروه آزمایشی",
            kind="group",
            enabled=True,
        )
        session.add(destination)
        session.commit()
        account_id = account.id
        destination_id = destination.id

    poller = BotUpdatePoller(
        app,
        prefix=f"telegram:{account_id}:",
        allowed_updates=["my_chat_member"],
        account_id=account_id,
    )
    poller._log_membership(
        {
            "chat": {"id": -100777, "title": "گروه آزمایشی"},
            "old_chat_member": {"status": "left"},
            "new_chat_member": {"status": "member"},
        }
    )

    with app.db.session() as session:
        assert session.get(Destination, destination_id).assigned_account_id == account_id
        row = session.get(Setting, f"telegram:{account_id}:membership_log")
        assert row is not None
        assert "-100777" in row.value_json


def test_unknown_chat_becomes_a_new_destination(app):
    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        account_id = account.id

    poller = BotUpdatePoller(app, prefix="telegram:3:", account_id=account_id)
    poller._log_membership(
        {
            "chat": {"id": -1001159857229, "title": "جراغیل"},
            "old_chat_member": {"status": "left"},
            "new_chat_member": {"status": "member"},
        }
    )

    with app.db.session() as session:
        created = (
            session.query(Destination)
            .filter(Destination.external_id == "-1001159857229")
            .first()
        )
        assert created is not None
        assert created.assigned_account_id == account_id
        assert created.enabled is True


def test_source_channel_is_never_turned_into_a_destination(app):
    from mpp.database import Source

    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        account_id = account.id
        source = session.query(Source).filter(Source.platform == "mock").first()
        source_external = source.external_id

    poller = BotUpdatePoller(app, prefix="telegram:3:", account_id=account_id)
    poller._log_membership(
        {
            "chat": {"id": source_external, "title": "منبع"},
            "old_chat_member": {"status": "left"},
            "new_chat_member": {"status": "administrator"},
        }
    )

    with app.db.session() as session:
        assert (
            session.query(Destination)
            .filter(Destination.external_id == source_external)
            .first()
            is None
        )


def test_leaving_a_chat_does_not_reassign_it(app):
    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        destination = Destination(
            platform="mock",
            external_id="-100888",
            title="گروه دوم",
            kind="group",
            assigned_account_id=None,
            enabled=True,
        )
        session.add(destination)
        session.commit()
        account_id = account.id
        destination_id = destination.id

    poller = BotUpdatePoller(app, prefix="telegram:9:", account_id=account_id)
    poller._log_membership(
        {
            "chat": {"id": -100888, "title": "گروه دوم"},
            "old_chat_member": {"status": "member"},
            "new_chat_member": {"status": "left"},
        }
    )

    with app.db.session() as session:
        assert session.get(Destination, destination_id).assigned_account_id is None
