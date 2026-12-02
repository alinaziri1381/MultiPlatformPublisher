"""Subscriber publish routes: mixed targets, isolated failures, live health."""

from __future__ import annotations

import asyncio

from mpp.config import MockConfig
from mpp.core import IncomingMessage
from mpp.core.platforms_result import PublishResult
from mpp.database.clock import utcnow
from mpp.platforms import MockAdapter
from tests.conftest import ingest

_sequence = {"n": 5000}


def _ingest_numeric(app, source_id: int, suffix: str = ""):
    """A source post with a real Telegram-style numeric message id.

    Forwarding (with source attribution) is refused for non-numeric ids, and
    this route test exercises the real forward path.
    """
    _sequence["n"] += 1
    return app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id=str(_sequence["n"]),
            date=utcnow(),
            text=f"سلام {suffix}",
            media=[],
            raw={"test": True},
        )
    )


class _FlakyTelegram(MockAdapter):
    """One destination publishes, the other fails: the route must not roll back."""

    platform = "telegram"

    async def forward(self, request):
        return await self.send(request)

    async def send(self, request):
        if request.destination_external_id.endswith("bad"):
            return PublishResult(
                status="failed", error_code="INSTAGRAM_HTTP_400", error_text="boom"
            )
        return PublishResult(status="published", remote_id="ok-telegram")


def _offsets(app, routes):
    with app.db.session() as session:
        from mpp.database import Destination

        rows = (
            session.query(Destination)
            .filter(Destination.id.in_([route.destination_id for route in routes]))
            .all()
        )
        return {row.id: row.assigned_account_id for row in rows}


def test_route_materialises_mixed_destinations(app, source_id):
    route = app.routes.create("ترکیبی", source_id=source_id)
    telegram = app.add_route_destination(
        route["id"], "telegram", "group", "@route-group"
    )
    story = app.add_route_destination(route["id"], "instagram", "story", "me")
    rubika = app.add_route_destination(
        route["id"], "rubika", "channel", "c0abcdef"
    )
    assert {item["platform"] for item in (telegram, story, rubika)} == {
        "telegram", "instagram", "rubika"
    }
    with app.db.session() as session:
        from mpp.database import Destination, RouteDestination

        assert session.query(Destination).filter(
            Destination.external_id.in_(["@route-group", "me", "c0abcdef"])
        ).count() == 3
        assert session.query(RouteDestination).count() == 3

    data = app.routes.list_routes(route_id=route["id"])[0]
    assert len(data["destinations"]) == 3
    assert all(item["health_status"] == "unverified" for item in data["destinations"])


def test_routing_emits_one_job_target_per_mixed_destination(app, source_id):
    route = app.routes.create("ترکیبی", source_id=source_id)
    app.add_route_destination(route["id"], "telegram", "group", "@route-group")
    app.add_route_destination(route["id"], "instagram", "story", "me")

    message_id = ingest(app, source_id, suffix="mix").message_id
    routes = app.routing.routes_for(message_id)
    assert len(routes) == 2
    operations = sorted(item.operation_type for item in routes)
    assert operations == ["channel_post", "story"]


def test_disabling_a_route_stops_its_targets(app, source_id):
    route = app.routes.create("خاموش", source_id=source_id)
    target = app.add_route_destination(
        route["id"], "telegram", "group", "@route-group"
    )
    message_id = ingest(app, source_id, suffix="off").message_id
    assert len(app.routing.routes_for(message_id)) == 1
    before = app.routes.destinations_for_source(source_id)
    assert [item["destination_id"] for item in before] == [target["destination_id"]]

    app.toggle_publish_route(route["id"], False)
    after = app.routes.destinations_for_source(source_id)
    assert after == []
    data = app.routes.list_routes(route_id=route["id"])[0]
    assert data["enabled"] is False


def test_one_blocked_destination_does_not_block_the_rest(app, source_id):
    app.adapters["telegram:bot"] = _FlakyTelegram(MockConfig(latency_ms=0))
    route = app.routes.create("ایزوله", source_id=source_id)
    app.add_route_destination(route["id"], "telegram", "group", "@route-ok")
    app.add_route_destination(route["id"], "telegram", "group", "@route-bad")

    result = _ingest_numeric(app, source_id, suffix="iso")
    routes = app.routing.routes_for(result.message_id)
    assert len(routes) == 2
    app.queue.enqueue(result.message_id, routes)
    accounts = _offsets(app, routes)

    outcomes = []
    for account_id in accounts.values():
        claimed = app.queue.claim_next(account_id)
        assert claimed is not None
        outcomes.append(asyncio.run(app.delivery.process(claimed)))

    assert "published" in outcomes
    assert any(status != "published" for status in outcomes), outcomes
    with app.db.session() as session:
        from mpp.database import Delivery

        statuses = {row.status for row in session.query(Delivery).all()}
    assert "published" in statuses
    assert len({status for status in statuses if status != "published"}) >= 1


def test_delivery_health_mirrors_onto_the_route(app, source_id):
    route = app.routes.create("سلامت", source_id=source_id)
    app.add_route_destination(route["id"], "telegram", "group", "@route-ok")
    app.adapters["telegram:bot"] = _FlakyTelegram(MockConfig(latency_ms=0))

    result = _ingest_numeric(app, source_id, suffix="health")
    routes = app.routing.routes_for(result.message_id)
    app.queue.enqueue(result.message_id, routes)
    claimed = app.queue.claim_next(_offsets(app, routes)[routes[0].destination_id])
    assert asyncio.run(app.delivery.process(claimed)) == "published"

    data = app.routes.list_routes(route_id=route["id"])[0]
    item = data["destinations"][0]
    assert item["health_status"] == "published"
    assert item["last_delivery_status"] == "published"
    assert data["healthy"] == 1


def test_destination_identifier_is_validated_by_the_engine(app, source_id):
    route = app.routes.create("اعتبار", source_id=source_id)
    try:
        app.add_route_destination(route["id"], "telegram", "group", "x")
    except ValueError as exc:
        assert "معتبر" in str(exc)
    else:  # pragma: no cover - the validator must refuse this
        raise AssertionError("an invalid Telegram destination was accepted")

    with app.db.session() as session:
        from mpp.database import RouteDestination

        assert session.query(RouteDestination).count() == 0


def test_route_summary_and_preview(app, source_id):
    route = app.routes.create("خلاصه", source_id=source_id)
    app.add_route_destination(route["id"], "telegram", "channel", "@route-news")
    message_id = ingest(app, source_id, suffix="preview").message_id

    preview = app.routes.preview_for_message(message_id)
    assert len(preview) == 1
    assert preview[0]["route_id"] == route["id"]
    summary = app.routes.summary()
    assert summary["routes"] >= 1
    assert summary["destinations"] >= 1
    assert summary["by_platform"].get("telegram", 0) >= 1
