from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request

from mpp.core import IncomingMedia, IncomingMessage
from mpp.dashboard import DashboardServer
from mpp.database import Delivery
from mpp.database.clock import utcnow
from tests.conftest import make_delivery


def test_source_gap_detection_and_resolution(app, source_id):
    app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id="100",
            date=utcnow(),
            text="پست ۱۰۰",
            media=[],
            raw={},
        )
    )
    # Sequential 101 -> no gap
    app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id="101",
            date=utcnow(),
            text="پست ۱۰۱",
            media=[],
            raw={},
        )
    )
    assert app.open_gaps() == []

    # Jump from 101 to 105 -> missing 102, 103, 104 (gap_size = 3)
    app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id="105",
            date=utcnow(),
            text="پست ۱۰۵",
            media=[],
            raw={},
        )
    )
    gaps = app.open_gaps()
    assert len(gaps) == 1
    assert gaps[0]["after"] == "101"
    assert gaps[0]["before"] == "105"
    assert gaps[0]["size"] == 3

    assert app.resolve_gap(gaps[0]["id"]) is True
    assert app.open_gaps() == []


def test_metrics_dedup_alerts_and_auto_backup(app, source_id):
    blob = b"\x89PNG\r\n\x1a\n" + b"same-image-payload" * 8
    app.ingest_message(
        IncomingMessage(
            source_id=source_id,
            source_message_id="m1",
            date=utcnow(),
            text="اول https://t.me/+CaSeToken1",
            media=[IncomingMedia(blob, "a.png", "image/png", 600, 400)],
            raw={},
        )
    )
    app.ingest_message(
        IncomingMessage(
            source_id=source_id,
            source_message_id="m2",
            date=utcnow(),
            text="دوم",
            media=[IncomingMedia(blob, "b.png", "image/png", 600, 400)],
            raw={},
        )
    )

    snap = app.metrics.snapshot(1)
    assert snap["message_ingested"] == 2
    assert snap["media_dedup_hit"] == 1
    assert "mpp_message_ingested 2" in app.metrics.prometheus(1)

    # Link auto-cataloged with case-preserved invite token
    links = app.links_overview()
    assert any(l["url"] == "https://t.me/+CaSeToken1" for l in links)

    # Backlog with zero published in last hour -> NO_THROUGHPUT alert
    codes = {a["code"] for a in app.check_alerts()}
    assert "NO_THROUGHPUT" in codes

    # Auto backup creates once, then skips while fresh
    first = app.maybe_auto_backup()
    assert first is not None
    assert app.maybe_auto_backup() is None


def test_dry_run_never_touches_network(app, source_id):
    res = app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id="dry-1",
            date=utcnow(),
            text="x" * 5000,
            media=[],
            raw={},
        )
    )
    preview = app.dry_run(res.message_id)
    assert len(preview) >= 1
    assert preview[0]["ok"] is False
    assert preview[0]["violations"][0]["code"] == "CAPTION_TOO_LONG"


def test_dashboard_http_endpoints_and_token_auth(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@mock-channel:denied", suffix="dash1"
    )
    asyncio.run(app.delivery.process(claimed))

    server = DashboardServer(app, host="127.0.0.1", port=0)
    from http.server import ThreadingHTTPServer

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server._handler())
    server._server = httpd
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/") as resp:
            html = resp.read().decode("utf-8")
            set_cookie = resp.headers.get("Set-Cookie", "")
            assert resp.status == 200
            assert "مرکز عملیات" in html
            # The session token only ever arrives as an HttpOnly cookie; it is
            # never rendered into the page itself.
            assert "HttpOnly" in set_cookie
            assert "SameSite=Strict" in set_cookie
            assert f"{DashboardServer.COOKIE_NAME}={server.token}" in set_cookie
            assert server.token not in html

        for endpoint in (
            "/api/status",
            "/api/capacity",
            "/api/destinations",
            "/api/review",
            "/api/unknown",
            "/api/gaps",
            "/api/links",
            "/api/audit",
        ):
            request = urllib.request.Request(
                f"{base}{endpoint}", headers={"X-MPP-Token": server.token}
            )
            with urllib.request.urlopen(request) as resp:
                assert resp.status == 200
                json.loads(resp.read().decode("utf-8"))

        # Reads are private data, not a public API: no credential -> 403.
        try:
            urllib.request.urlopen(f"{base}/api/status")
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        # POST without token -> 403
        req_bad = urllib.request.Request(
            f"{base}/api/approve",
            data=json.dumps({"id": claimed.delivery_id, "approve": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req_bad)
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        # POST with valid token -> 200 and re-queues delivery
        req_ok = urllib.request.Request(
            f"{base}/api/approve",
            data=json.dumps({"id": claimed.delivery_id, "approve": True}).encode(),
            headers={
                "Content-Type": "application/json",
                "X-MPP-Token": server.token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req_ok) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        with app.db.session() as session:
            assert session.get(Delivery, claimed.delivery_id).status == "pending"

        # The HttpOnly cookie alone authenticates a POST, so the browser panel
        # works without ever exposing the token to page JavaScript.
        req_cookie = urllib.request.Request(
            f"{base}/api/global-stop",
            data=json.dumps({"stop": False}).encode(),
            headers={
                "Content-Type": "application/json",
                "Cookie": f"{DashboardServer.COOKIE_NAME}={server.token}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_cookie) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert payload["ok"] is True
            assert payload["global_stop"] is False

        # An unknown POST path is a clean 404, never a stack trace.
        req_unknown = urllib.request.Request(
            f"{base}/api/does-not-exist",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-MPP-Token": server.token,
            },
            method="POST",
        )
        try:
            urllib.request.urlopen(req_unknown)
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()
