from __future__ import annotations

import time

import pytest

from mpp.dashboard import _action_add_bot, _task_error
from mpp.platforms import telegram_joiner
from mpp.platforms.telegram_session import SessionNotConfigured
from tests.conftest import make_delivery


def test_value_error_becomes_a_readable_sentence():
    message, detail = _task_error(ValueError("مقدار نامعتبر"))
    assert "مقدار نامعتبر" in message
    assert "ValueError" not in message
    assert detail.startswith("ValueError:")


def test_empty_value_error_has_a_fallback_sentence():
    message, _ = _task_error(ValueError())
    assert message.strip()
    assert "ValueError" not in message


def test_session_not_configured_is_explained():
    message, _ = _task_error(SessionNotConfigured("api_id و api_hash تنظیم نشده است"))
    assert "api_id" in message
    assert "SessionNotConfigured" not in message


def test_unauthorized_session_is_explained():
    message, _ = _task_error(RuntimeError("the personal session is not authorized"))
    assert "سشن" in message


def test_connection_error_is_explained():
    message, _ = _task_error(ConnectionError("tunnel refused"))
    assert "تونل" in message


def test_unknown_error_stays_understandable():
    message, detail = _task_error(RuntimeError("weird internal state"))
    assert "خطای پیش" in message
    assert "RuntimeError" in detail
    assert "RuntimeError" not in message


def test_task_record_carries_the_friendly_message(app):
    from mpp.dashboard import DashboardServer

    server = DashboardServer(app, host="127.0.0.1", port=0)

    def boom(_record):
        raise ValueError("bad input")

    record = server._start_task("boom", boom)
    deadline = time.monotonic() + 5
    while record["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert record["state"] == "error"
    assert "bad input" in record["error"]
    assert "ValueError" not in record["error"]
    assert record["error_type"] == "ValueError"


def test_joiner_build_refuses_without_api_credentials(app):
    with pytest.raises(SessionNotConfigured) as error:
        telegram_joiner.build(app.config, allow_prompt=False)
    assert "api_id" in str(error.value)


def test_add_bot_task_raises_a_clear_persian_error(app, source_id):
    """Root cause of 'task add-bot failed: ValueError': api_id=0 reached
    Telethon, which raised a bare ValueError from the worker thread."""
    from mpp.database import Account, Delivery, Destination

    claimed = make_delivery(app, source_id)
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "needs_manager_review"
        delivery.last_error_code = "BOT_NOT_MEMBER"
        destination = session.get(Destination, delivery.destination_id)
        destination.platform = "telegram"
        destination.external_id = "-1001234567890"
        session.add(
            Account(
                platform="telegram",
                kind="user",
                label="personal",
                status="active",
                enabled=True,
            )
        )
        session.commit()

    record = {"lines": []}
    with pytest.raises(SessionNotConfigured) as error:
        _action_add_bot(record, app)
    text = str(error.value)
    assert "api_id" in text
    assert "my.telegram.org" in text
    assert "ValueError" not in text
