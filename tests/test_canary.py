from __future__ import annotations

import dataclasses

import pytest

from mpp.canary import CanaryError, CanaryRunner, validate_targets
from mpp.config import CanaryConfig
from mpp.database import Destination, Source
from mpp.platforms.telegram_bot import TelegramAPIError, TelegramBotAdapter


def _config(app, **values):
    return dataclasses.replace(
        app.config, canary=CanaryConfig(enabled=True, **values)
    )


def test_plan_is_blocked_until_targets_are_configured(app):
    report = CanaryRunner(app).plan()
    assert report["mode"] == "plan"
    assert report["ok"] is False
    assert report["checks"][0]["status"] == "BLOCKED"


def test_targets_must_exactly_match_configuration(app):
    config = _config(app, channel_id="@mpp-canary-channel", group_id="@mpp-canary-group")
    with pytest.raises(CanaryError, match="must exactly match"):
        validate_targets(
            config, app.db, "@mpp-canary-channel", "@some-other-group"
        )


def test_a_real_source_can_never_be_a_canary_target(app, source_id):
    with app.db.session() as session:
        source = session.get(Source, source_id)
        channel = source.external_id
    config = _config(app, channel_id=channel, group_id="@mpp-canary-group")
    with pytest.raises(CanaryError, match="real source/destination"):
        validate_targets(config, app.db, channel, "@mpp-canary-group")


def test_a_real_destination_can_never_be_a_canary_group(app):
    with app.db.session() as session:
        session.add(
            Destination(
                platform="telegram", external_id="@customer-group",
                title="customer", kind="group",
            )
        )
        session.commit()
    config = _config(app, channel_id="@mpp-canary-channel", group_id="@customer-group")
    with pytest.raises(CanaryError, match="real source/destination"):
        validate_targets(config, app.db, "@mpp-canary-channel", "@customer-group")


def test_clean_targets_pass_the_guard(app):
    config = _config(app, channel_id="@mpp-canary-channel", group_id="@mpp-canary-group")
    channel, group = validate_targets(
        config, app.db, "@mpp-canary-channel", "@mpp-canary-group"
    )
    assert (channel, group) == ("@mpp-canary-channel", "@mpp-canary-group")


def test_disabled_canary_refuses_live_run(app):
    with pytest.raises(CanaryError, match="disabled"):
        validate_targets(app.config, app.db, "@test-channel", "@test-group")


def test_floodwait_classifier_retries_after_the_stated_delay():
    adapter = TelegramBotAdapter("123:token")
    result = adapter._error_result(
        TelegramAPIError("Too Many Requests: retry after 7", 429, {"retry_after": 7})
    )
    assert result.error_code == "FLOOD_WAIT"
    assert result.retry_after == 7
