from __future__ import annotations

from dataclasses import replace

from mpp.app import App
from mpp.config import SchedulerConfig
from mpp.core import IncomingMessage
from mpp.database import Account, Delivery, Destination, Message
from mpp.database.clock import utcnow
from tests.conftest import make_config


def _app(tmp_path, limit: int) -> App:
    config = replace(
        make_config(tmp_path),
        scheduler=replace(SchedulerConfig(), max_destinations_per_job=limit),
    )
    return App(config, configure_logs=False)


def _seed(app: App, count: int, source_id: int) -> None:
    with app.db.session() as session:
        account = session.query(Account).filter(Account.platform == "mock").first()
        for index in range(count):
            session.add(
                Destination(
                    platform="mock",
                    external_id=f"@cap-{index}",
                    title=f"cap {index}",
                    kind="group",
                    assigned_account_id=account.id,
                    enabled=True,
                )
            )
        session.commit()


def _source_id(app: App) -> int:
    from mpp.database import Source

    with app.db.session() as session:
        return session.query(Source).filter(Source.platform == "mock").first().id


def _publish(app: App, source_id: int, suffix: str) -> set[int]:
    result = app.ingest_message(
        IncomingMessage(
            source_id=source_id,
            source_message_id=f"limit-{suffix}",
            date=utcnow(),
            text="خودرو 📞",
            media=[],
            raw={},
        )
    )
    assert result.job_id is not None
    with app.db.session() as session:
        rows = session.query(Delivery).filter(Delivery.job_id == result.job_id).all()
        return {row.destination_id for row in rows}


def test_limit_caps_deliveries_per_post_and_rotates(tmp_path):
    app = _app(tmp_path, limit=20)
    try:
        app.init_defaults()
        source_id = _source_id(app)
        _seed(app, 25, source_id)

        first = _publish(app, source_id, "a")
        second = _publish(app, source_id, "b")

        # 25 created + the default mock destination, capped at 20 each time.
        assert len(first) == 20
        assert len(second) == 20
        # Rotation: the second post must not repeat the same groups.
        assert first != second
        assert len(first | second) > 20
        assert len(first & second) < 20
    finally:
        app.close()


def test_round_robin_cursor_is_per_source(tmp_path):
    app = _app(tmp_path, limit=20)
    try:
        app.init_defaults()
        source_a = _source_id(app)
        from mpp.database import Source

        with app.db.session() as session:
            source_b = Source(
                platform="mock", external_id="mock-source-b", title="second"
            )
            session.add(source_b)
            session.commit()
            source_b_id = int(source_b.id)
        _seed(app, 25, source_a)

        first_a = _publish(app, source_a, "a1")
        first_b = _publish(app, source_b_id, "b1")
        # Each source starts at the beginning of its own rotation. With one
        # global cursor, B would have started after A's last destination.
        assert first_a == first_b

        second_a = _publish(app, source_a, "a2")
        assert second_a != first_a

        from mpp.database import Setting

        with app.db.session() as session:
            keys = {
                row.key
                for row in session.query(Setting)
                .filter(Setting.key.like("routing_cursor:%"))
                .all()
            }
        assert f"routing_cursor:{source_a}" in keys
        assert f"routing_cursor:{source_b_id}" in keys
    finally:
        app.close()


def test_zero_limit_routes_every_destination(tmp_path):
    app = _app(tmp_path, limit=0)
    try:
        app.init_defaults()
        source_id = _source_id(app)
        _seed(app, 5, source_id)

        routes = _publish(app, source_id, "all")
        with app.db.session() as session:
            enabled = session.query(Destination).filter(
                Destination.enabled.is_(True)
            ).count()
        assert len(routes) == enabled
    finally:
        app.close()


def test_limit_never_truncates_a_small_fanout(tmp_path):
    app = _app(tmp_path, limit=20)
    try:
        app.init_defaults()
        source_id = _source_id(app)
        routes = _publish(app, source_id, "small")
        # Only the default mock destination exists: nothing is dropped.
        assert len(routes) == 1
        with app.db.session() as session:
            message = session.query(Message).first()
            assert message is not None
    finally:
        app.close()
