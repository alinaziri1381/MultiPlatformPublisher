from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from mpp.security import autostart


@pytest.fixture
def appdata(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "appdata"
    monkeypatch.setenv("APPDATA", str(folder))
    return folder


def _exe(tmp_path: Path) -> Path:
    exe = tmp_path / "mpp.exe"
    exe.write_text("stub", encoding="utf-8")
    return exe


def test_enable_writes_a_hidden_launcher_in_the_startup_folder(appdata, tmp_path):
    exe = _exe(tmp_path)
    result = autostart.enable(tmp_path, exe)

    path = Path(result["path"])
    assert path.parent.name == "Startup"
    assert path.parent.parent.name == "Programs"
    text = path.read_text(encoding="utf-8")
    assert "sh.Run" in text
    assert "run --confirm-live" in text
    # 0 = hidden window, False = do not wait.
    assert ", 0, False" in text
    assert str(exe) in text
    assert str(tmp_path.resolve()) in text


def test_status_reports_the_command_and_disable_removes_it(appdata, tmp_path):
    exe = _exe(tmp_path)
    autostart.enable(tmp_path, exe, arguments="run")

    state = autostart.status()
    assert state["enabled"] is True
    assert state["exe"] == str(exe)
    assert state["arguments"] == "run"

    assert autostart.disable()["removed"] is True
    assert autostart.status()["enabled"] is False
    # Disabling twice is not an error.
    assert autostart.disable()["removed"] is False


def test_a_missing_executable_is_refused(appdata, tmp_path):
    with pytest.raises(autostart.AutostartError):
        autostart.enable(tmp_path, tmp_path / "missing.exe")


def test_cli_enable_and_disable(appdata, tmp_path, config, capsys):
    from mpp.cli import cmd_autostart

    exe = _exe(tmp_path)
    code = cmd_autostart(
        SimpleNamespace(action="enable", exe=str(exe), arguments="", json=False),
        config,
    )
    assert code == 0
    assert "autostart enabled" in capsys.readouterr().out

    code = cmd_autostart(SimpleNamespace(action="status", json=True), config)
    assert code == 0
    assert '"enabled": true' in capsys.readouterr().out

    code = cmd_autostart(SimpleNamespace(action="disable", json=False), config)
    assert code == 0
    assert "autostart removed" in capsys.readouterr().out
