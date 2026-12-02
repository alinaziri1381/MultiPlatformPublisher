from __future__ import annotations

import json
import os
import subprocess
import sys

from mpp.config import PROJECT_ROOT


def _run(args: list[str], root) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["MPP_ROOT"] = str(root)
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    # Persian CLI output is UTF-8; the Windows default locale is cp1252.
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "mpp", *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


def test_cli_init_and_demo(tmp_path):
    init = _run(["init"], tmp_path)
    assert init.returncode == 0, init.stderr
    assert "initialized" in init.stdout

    demo = _run(["demo", "--count", "1"], tmp_path)
    assert demo.returncode == 0, demo.stderr
    assert "published" in demo.stdout


def test_cli_import_destinations_from_desktop_export(tmp_path):
    _run(["init"], tmp_path)
    export = tmp_path / "result.json"
    export.write_text(
        json.dumps(
            {
                "chats": {
                    "list": [
                        {"name": "g1", "type": "private_supergroup", "id": 1234567890},
                        {"name": "c1", "type": "public_channel", "id": 987654321},
                        {"name": "g2", "type": "private_group", "id": 555111},
                        {"name": "me", "type": "private", "id": 248157325},
                    ]
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    dry = _run(["import-destinations", "--from", str(export)], tmp_path)
    assert dry.returncode == 0, dry.stderr
    assert "-1001234567890" in dry.stdout
    assert "-100987654321" in dry.stdout
    assert "-555111" in dry.stdout
    assert "skipped me" in dry.stdout
    assert "dry listing" in dry.stdout

    account = _run(
        ["add-account", "--platform", "telegram", "--label", "manager-bot",
         "--kind", "bot", "--token", "123:test"],
        tmp_path,
    )
    assert account.returncode == 0, account.stderr

    applied = _run(["import-destinations", "--from", str(export), "--apply"], tmp_path)
    assert applied.returncode == 0, applied.stderr
    assert "created 3 destination(s)" in applied.stdout

    again = _run(["import-destinations", "--from", str(export), "--apply"], tmp_path)
    assert again.returncode == 0, again.stderr
    assert "nothing to add" in again.stdout


def test_cli_help_lists_studio(tmp_path):
    result = _run(["--help"], tmp_path)
    assert result.returncode == 0
    assert "studio" in result.stdout


def test_cli_status(tmp_path):
    _run(["init"], tmp_path)
    status = _run(["status"], tmp_path)
    assert status.returncode == 0, status.stderr
    assert "وضعیت" in status.stdout
