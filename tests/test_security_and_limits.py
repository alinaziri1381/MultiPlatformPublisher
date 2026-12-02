from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

import pytest

from mpp.customers.onboarding import OnboardingError, OnboardingService
from mpp.customers.payments import ReceiptPending
from mpp.dashboard import DashboardServer
from mpp.tunnel.profiles import TunnelProfileError
from tests.test_cli import _run

CARD = "6104337380460277"
PLAN = "basic"


# ------------------------------------------------------------ dashboard CSRF


@pytest.fixture
def dashboard(app):
    server = DashboardServer(app, host="127.0.0.1", port=0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server._handler())
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield server, base
    finally:
        httpd.shutdown()
        httpd.server_close()


def _post(base: str, path: str, token: str, payload: dict, origin: str = "") -> int:
    headers = {"Content-Type": "application/json", "X-MPP-Token": token}
    if origin:
        headers["Origin"] = origin
    request = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_a_foreign_origin_cannot_write_through_the_browser_cookie(dashboard):
    server, base = dashboard
    status = _post(
        base, "/api/global-stop", server.token, {"stop": True},
        origin="https://evil.example",
    )
    assert status == 403


def test_the_dashboard_itself_can_still_write(dashboard):
    server, base = dashboard
    assert _post(
        base, "/api/global-stop", server.token, {"stop": False}, origin=base
    ) == 200


# ------------------------------------------------------- concurrent payments


def _customer(app, code: str, telegram_id: str) -> int:
    customer = app.customers.create_customer(code, plan_code=PLAN)
    app.onboarding.set_telegram_user_id(int(customer["id"]), telegram_id)
    return int(customer["id"])


def _receipt(app, customer_id: int, file_id: str) -> dict:
    return app.payments.create_receipt(
        customer_id, PLAN, 150_000, file_id=file_id,
        telegram_user_id=str(customer_id), actor="test",
    )


def test_concurrent_receipts_for_one_customer_leave_exactly_one_pending(app):
    app.payments.save_settings(card_number=CARD, card_owner="آزمون")
    customer_id = _customer(app, "race-1", "900001")

    def submit(number: int) -> str:
        try:
            _receipt(app, customer_id, f"file-{number}")
            return "created"
        except ReceiptPending:
            return "refused"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(submit, range(6)))

    assert outcomes.count("created") == 1
    assert outcomes.count("refused") == 5
    assert app.payments.pending_count() == 1


def test_two_customers_can_pay_at_the_same_time(app):
    app.payments.save_settings(card_number=CARD, card_owner="آزمون")
    ids = [_customer(app, f"race-{n}", f"91000{n}") for n in (1, 2)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda cid: _receipt(app, cid, f"f-{cid}"), ids))

    assert {row["customer_id"] for row in rows} == set(ids)
    assert app.payments.pending_count() == 2


def test_deciding_one_receipt_does_not_touch_the_other(app):
    app.payments.save_settings(card_number=CARD, card_owner="آزمون")
    first = _customer(app, "decide-1", "920001")
    second = _customer(app, "decide-2", "920002")
    one = _receipt(app, first, "a")
    two = _receipt(app, second, "b")

    app.payments.decide(one["id"], approve=True, actor="owner")

    assert app.payments.receipt(one["id"])["status"] == "approved"
    assert app.payments.receipt(two["id"])["status"] == "pending"
    assert app.payments.pending_count() == 1
    # The second customer's own subscription was not activated by that click.
    assert app.customers.get_customer(second)["plan_code"] == PLAN


# -------------------------------------------------------- hostile tunnel input


@pytest.mark.parametrize(
    "hostile",
    [
        "vless://11111111-1111-1111-1111-111111111111@example.com:443\nvmess://evil",
        "vless://id@example.com:443\r\nHost: evil",
        "vless://id@example.com:443#" + "x" * 5000,
        "javascript:alert(document.cookie)",
        "file:///C:/Windows/win.ini",
        "vless://@example.com:443",
    ],
)
def test_hostile_tunnel_strings_are_refused_and_not_stored(app, hostile):
    with pytest.raises((TunnelProfileError, ValueError)):
        app.tunnel_profiles.save("hostile", hostile)
    assert app.tunnel_profiles.list_profiles() == []


def test_profile_names_are_single_line(app):
    profile = app.tunnel_profiles.save(
        "line one\nline two",
        "vless://11111111-1111-1111-1111-111111111111@example.com:443?type=tcp",
    )
    assert "\n" not in profile["name"]
    assert profile["name"] == "line one line two"


# ------------------------------------------------------ telegram error paths


class _TelegramFailure(Exception):
    def __init__(self, message: str, code: int | None = None, retry_after: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def _service(app, token_call) -> OnboardingService:
    return OnboardingService(app, call_token=token_call)


def test_flood_wait_is_reported_and_the_slot_stays_unverified(app):
    customer_id = _customer(app, "tg-429", "930001")
    service = _service(app, lambda token, method, fields: _raise(_TelegramFailure(
        "Too Many Requests", code=429, retry_after=17,
    )))
    service.record_consent(customer_id, consent=True, actor="test")

    with pytest.raises(OnboardingError) as error:
        service.submit_bot(customer_id, 1, "123456:secret-token", actor="test")

    assert "429" in str(error.value) and "17" in str(error.value)
    slot = service.row(customer_id)["slot1"]
    assert slot["status"] != "verified"
    assert "429" in slot.get("last_error", "")


def test_a_banned_bot_is_refused_with_the_telegram_reason(app):
    customer_id = _customer(app, "tg-403", "930002")
    service = _service(app, lambda token, method, fields: {
        "ok": False, "error_code": 403,
        "description": "Forbidden: bot is not a member of the channel chat",
    })
    service.record_consent(customer_id, consent=True, actor="test")

    with pytest.raises(OnboardingError) as error:
        service.submit_bot(customer_id, 1, "123456:another-token", actor="test")

    assert "Forbidden" in str(error.value)
    assert service.row(customer_id)["slot1"]["status"] != "verified"


def _raise(exc: BaseException):
    raise exc


# --------------------------------------------------------------- CLI --json


def test_cli_status_json_is_machine_readable(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0
    result = _run(["--json", "status"], tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict) and payload
