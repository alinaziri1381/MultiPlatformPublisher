"""Operations console CLI: JSON output, validation, exit codes and secret masking."""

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
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "mpp", *args],
        cwd=PROJECT_ROOT,
        check=False,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def _json(args: list[str], root) -> tuple[int, object]:
    result = _run(args, root)
    assert result.returncode == 0, result.stderr
    return result.returncode, json.loads(result.stdout)


def test_credentials_and_sessions_never_print_the_hash(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0
    secret_hash = "q" * 32

    _code, payload = _json(
        ["credentials", "add", "--label", "primary", "--api-id", "12345",
         "--api-hash", secret_hash, "--json"],
        tmp_path,
    )
    assert payload["api_hash"] == "••••••••"
    assert secret_hash not in json.dumps(payload)
    credential_id = payload["id"]

    result = _run(["credentials", "list", "--json"], tmp_path)
    assert result.returncode == 0, result.stderr
    assert secret_hash not in result.stdout
    assert json.loads(result.stdout)[0]["label"] == "primary"

    _, session = _json(
        ["sessions", "register", "--label", "alpha",
         "--credential-id", str(credential_id), "--phone", "+989121234567", "--json"],
        tmp_path,
    )
    assert session["session_file"].endswith(f"account-{session['id']}.session")
    assert "sessions" in session["session_file"].replace("\\", "/")
    assert session["status"] == "unknown"

    # The phone number is stored masked; the full number never comes back.
    listed = _run(["sessions", "list", "--json"], tmp_path)
    assert listed.returncode == 0, listed.stderr
    assert "+989121234567" not in listed.stdout
    row = json.loads(listed.stdout)[0]
    assert row["phone_masked"].startswith("+989")
    assert row["credential"] == "primary"


def test_plans_quota_and_moderation_console(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0

    _, plan = _json(["plans", "save", "silver", "--name", "Silver",
                     "--groups", "5", "--active", "--json"], tmp_path)
    assert plan["code"] == "silver" and plan["group_limit"] == 5
    _, plans = _json(["plans", "list", "--json"], tmp_path)
    assert any(row["code"] == "silver" for row in plans)

    created = _run(["add-customer", "--code", "acme", "--plan", "silver"], tmp_path)
    assert created.returncode == 0, created.stderr

    _, quota = _json(["quota", "set-daily", "acme", "--limit", "7", "--json"], tmp_path)
    assert quota["daily_limit"] == 7
    _, shown = _json(["quota", "show", "acme", "--json"], tmp_path)
    assert shown["daily_limit"] == 7 and shown["plan_code"] == "silver"

    _, rule = _json(["moderation", "add-rule", "--name", "test-word",
                     "--pattern", "forbidden-word", "--json"], tmp_path)
    assert rule["action"] == "block"
    _, verdict = _json(["moderation", "inspect", "--text", "this has forbidden-word in it",
                        "--json"], tmp_path)
    assert verdict["allowed"] is False
    _, clean = _json(["moderation", "inspect", "--text", "a perfectly fine post", "--json"], tmp_path)
    assert clean["allowed"] is True

    disabled = _run(["moderation", "disable-rule", str(rule["id"]), "--json"], tmp_path)
    assert disabled.returncode == 0, disabled.stderr
    assert json.loads(disabled.stdout)["enabled"] is False


def test_helpers_and_repetition_chains(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0
    assert _run(["add-customer", "--code", "acme", "--credits", "100"], tmp_path).returncode == 0

    _, helper = _json(["helpers", "register", "--telegram-id", "4242",
                       "--username", "volunteer", "--json"], tmp_path)
    assert helper["promo_code"] == "HELP-2026"
    _, helpers = _json(["helpers", "list", "--json"], tmp_path)
    assert [row["telegram_user_id"] for row in helpers] == ["4242"]
    _, assigned = _json(["helpers", "assign", str(helper["id"]), "--json"], tmp_path)
    assert assigned["ok"] is False and "no eligible destination" in assigned["reason"]

    _, chain = _json(["chains", "create", "--customer", "acme", "--name", "daily",
                      "--interval", "20", "--max", "3", "--json"], tmp_path)
    assert chain["interval_minutes"] == 20 and chain["max_repetitions"] == 3
    _, message = _json(["chains", "add-message", str(chain["id"]),
                        "--text", "hello from the chain", "--json"], tmp_path)
    assert message["chain_id"] == chain["id"]
    _, chains = _json(["chains", "list", "--customer", "acme", "--json"], tmp_path)
    assert chains[0]["messages"] == 1
    _, dry = _json(["chains", "run", str(chain["id"]), "--json"], tmp_path)
    assert dry["ok"] is False and dry["reason"] == "customer has no active groups"
    _, moved = _json(["chains", "interval", str(chain["id"]), "--minutes", "30", "--json"], tmp_path)
    assert moved["interval_minutes"] == 30


def test_invalid_input_returns_exit_code_two_with_one_clear_error(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0

    cases = [
        ["credentials", "remove", "999", "--confirm", "--json"],
        ["credentials", "add", "--label", "bad", "--api-id", "0", "--api-hash", "x" * 32],
        ["bots", "remove", "1"],
        ["tunnels", "add", "--uri", "not-a-tunnel-uri"],
        ["quota", "set-daily", "missing-customer", "--limit", "5"],
        ["helpers", "set-task", "999", "not-a-status"],
        ["chains", "create", "--customer", "missing"],
    ]
    for argv in cases:
        result = _run(argv, tmp_path)
        assert result.returncode == 2, (argv, result.stdout, result.stderr)
        assert result.stderr.startswith("error: "), (argv, result.stderr)
        assert "Traceback" not in result.stderr


def test_json_flag_before_the_subcommand_also_works(tmp_path):
    assert _run(["init"], tmp_path).returncode == 0
    result = _run(["--json", "plans", "list"], tmp_path)
    assert result.returncode == 0, result.stderr
    assert isinstance(json.loads(result.stdout), list)