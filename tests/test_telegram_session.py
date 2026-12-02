from __future__ import annotations

import pytest

from mpp.config import load_config
from mpp.platforms import telegram_session


def _config(tmp_path, **telegram):
    (tmp_path / "config").mkdir()
    lines = ["[app]", "mock_mode = true", "", "[telegram]"]
    for key, value in telegram.items():
        rendered = f'"{value}"' if isinstance(value, str) else str(value)
        lines.append(f"{key} = {rendered}")
    (tmp_path / "config" / "settings.toml").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return load_config(root=tmp_path)


def test_session_path_is_under_the_project_root(tmp_path):
    config = _config(tmp_path)
    assert telegram_session.session_file(config) == tmp_path / "data" / "user.session"


def test_status_without_credentials_is_not_configured(tmp_path):
    state = telegram_session.status(_config(tmp_path))
    assert state.configured is False
    assert state.session_exists is False
    assert state.ready is False
    assert "api_id" in state.error


def test_login_refuses_without_credentials(tmp_path):
    # A phone number alone can never open an MTProto session.
    with pytest.raises(telegram_session.SessionNotConfigured):
        telegram_session.login(_config(tmp_path), phone="+989120000000")


def test_status_with_credentials_but_no_session_does_not_log_in(tmp_path):
    state = telegram_session.status(
        _config(tmp_path, api_id=12345, api_hash="abc123")
    )
    assert state.configured is True
    assert state.session_exists is False
    assert state.authorized is False
    assert state.ready is False


def test_logout_removes_the_local_session_file(tmp_path):
    config = _config(tmp_path)
    path = telegram_session.session_file(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-session")

    assert telegram_session.logout(config) is True
    assert not path.exists()
    assert telegram_session.session_file(config).exists() is False


def test_logout_without_a_session_reports_nothing_removed(tmp_path):
    assert telegram_session.logout(_config(tmp_path)) is False


def test_mask_phone_keeps_only_the_edges():
    assert telegram_session.mask_phone("+989121234567") == "+989***67"
    assert telegram_session.mask_phone("") == ""
