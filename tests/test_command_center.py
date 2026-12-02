"""The desktop command center: server contract, assets and safe actions."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from mpp.dashboard import ASSET_NAMES, DashboardServer
from mpp.database import Delivery
from tests.conftest import make_delivery


def _serve(app):
    server = DashboardServer(app, host="127.0.0.1", port=0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server._handler())
    server._server = httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return server, httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _post(base, path, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-MPP-Token"] = token
    request = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def _get(base, path, token=None):
    headers = {"X-MPP-Token": token} if token else {}
    request = urllib.request.Request(f"{base}{path}", headers=headers)
    return urllib.request.urlopen(request)


def test_command_center_page_and_vector_assets(app):
    server, httpd, base = _serve(app)
    try:
        with urllib.request.urlopen(f"{base}/") as response:
            html = response.read().decode("utf-8")
            cookie = response.headers.get("Set-Cookie", "")
            assert response.status == 200
            assert "مرکز عملیات" in html
            assert "پایپ‌لاین هوشمند" in html
            assert "/assets/logo.png" in html
            assert "کنسول استریم زنده" in html
            assert server.token not in html
            assert "HttpOnly" in cookie and "SameSite=Strict" in cookie

        # Every generated design asset is embedded in the page and served.
        for name in sorted(ASSET_NAMES):
            assert f"/assets/{name}.png" in html, name
            with urllib.request.urlopen(f"{base}/assets/{name}.png") as response:
                body = response.read()
                assert response.status == 200
                assert response.headers["Content-Type"] == "image/png"
                assert body[:8] == b"\x89PNG\r\n\x1a\n"

        # Path traversal / unknown names are a clean 404, never a file.
        for bad in ("/assets/../../../config/settings.toml", "/assets/unknown.png"):
            try:
                urllib.request.urlopen(f"{base}{bad}")
                raise AssertionError("expected 404")
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_command_center_payload_follows_real_deliveries(app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@mock-channel:denied", suffix="cc1"
    )
    asyncio.run(app.delivery.process(claimed))
    with app.db.session() as session:
        assert session.get(Delivery, claimed.delivery_id).status == "needs_manager_review"

    server, httpd, base = _serve(app)
    try:
        with _get(base, "/api/command-center", server.token) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert set(payload) >= {
        "status",
        "pipeline",
        "destinations",
        "destination_counts",
        "review",
        "tunnel",
        "session",
        "telemetry",
    }
    assert len(payload["pipeline"]) == 5
    row = next(
        item for item in payload["destinations"] if item["external_id"] == "@mock-channel:denied"
    )
    assert row["state"] in {"bot_not_member", "permission", "review", "active"}
    assert row["parked"] >= 1
    assert payload["review"]["count"] >= 1
    assert payload["telemetry"]
    assert payload["status"]["mode"] in {"MOCK", "LIVE"}


def test_writes_need_the_cookie_and_fail_safely_without_a_personal_account(app):
    server, httpd, base = _serve(app)
    try:
        # No cookie and no token -> 403, nothing changes.
        try:
            _post(base, "/api/global-stop", {"stop": True})
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
        assert app.state.is_global_stop() is False

        # With the session token the real backend is called.
        status, payload = _post(base, "/api/global-stop", {"stop": True}, server.token)
        assert status == 200 and payload["global_stop"] is True
        assert app.state.is_global_stop() is True
        _post(base, "/api/global-stop", {"stop": False}, server.token)

        # Account switching without a personal account is refused, not crashed.
        try:
            _post(base, "/api/actions/switch-to-user", {"apply": True}, server.token)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            body = json.loads(exc.read().decode("utf-8"))
            assert "اکانت شخصی" in body["error"]

        # Starting a login without api_id/api_hash explains what is missing.
        try:
            _post(base, "/api/login/start", {"phone": "+989120000000"}, server.token)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            body = json.loads(exc.read().decode("utf-8"))
            assert "اعتبارنامهٔ API" in body["error"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_tunnel_and_session_endpoints_expose_state_without_secrets(app):
    server, httpd, base = _serve(app)
    try:
        with _get(base, "/api/tunnel", server.token) as response:
            tunnel = json.loads(response.read().decode("utf-8"))
        with _get(base, "/api/session", server.token) as response:
            session = json.loads(response.read().decode("utf-8"))
        with _get(base, "/api/task?id=missing", server.token) as response:
            task = json.loads(response.read().decode("utf-8"))
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert {"listener", "listener_ready", "fail_closed", "ping_ms"} <= set(tunnel)
    assert "api_hash" not in json.dumps(tunnel)
    assert {"configured", "session_exists", "ready"} <= set(session)
    assert task.get("error") == "not found"


def test_desktop_window_helper_never_raises_on_this_machine():
    from mpp.admin.desktop import find_app_browser

    found = find_app_browser()
    assert found is None or found.lower().endswith((".exe",))


@pytest.mark.parametrize("path", ["/api/capacity", "/api/destinations", "/api/review"])
def test_existing_read_endpoints_still_answer(app, path):
    server, httpd, base = _serve(app)
    try:
        with _get(base, path, server.token) as response:
            assert response.status == 200
            json.loads(response.read().decode("utf-8"))
        try:
            _get(base, path)
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
