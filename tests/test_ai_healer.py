"""The diagnostic assistant: health report, allowlisted repairs and chat loop."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx

from mpp.ai.assistant import AiAssistantClient, AssistantReply
from mpp.ai.healer import (
    HEAL_TOOLS,
    HealToolbox,
    HealerChat,
    build_health,
    redact,
)

TOKEN = "123456789:AAFakeTokenValueForTestsOnly1234567890"
SECRET = "sk-testSecretValue1234567890"


class FakeState:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def audit(self, actor, action, target_type="", target_id="", detail=None):
        self.rows.append(
            {"actor": actor, "action": action, "detail": detail or {}}
        )


class FakeAI:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    async def complete(self, messages, **kwargs):
        self.calls.append({"messages": list(messages), **kwargs})
        return self.replies.pop(0)


class FakeSettings:
    def __init__(self, *, enabled=True, key=True):
        self.data = {
            "enabled": enabled,
            "api_key_present": key,
            "model_name": "gpt-4o-mini",
            "base_url": "https://api.openai.com/v1",
            "proxy_active": False,
            "api_key_masked": "••••" if key else "—",
        }

    def public(self):
        return dict(self.data)


async def _recheck(limit=300, **kwargs):
    return {"requeued": 1, "expired": 0, "checked": 1}


def _app(**overrides):
    state = FakeState()
    app = SimpleNamespace(
        state=state,
        db=object(),
        config=SimpleNamespace(
            logging=SimpleNamespace(dir=overrides.get("log_dir", "/nonexistent")),
            data_dir=overrides.get("data_dir", "/tmp"),
        ),
        ai=FakeAI(overrides.get("replies") or []),
        ai_assistant=FakeSettings(
            enabled=overrides.get("enabled", True),
            key=overrides.get("key", True),
        ),
        status=lambda: {
            "mode": "live",
            "queue": {"pending": 17, "publishing": 1},
            "bot": {"last_error": f"URLError {TOKEN} {SECRET}"},
        },
        tunnel=SimpleNamespace(
            status=lambda probe=False: {
                "running": False,
                "listener": "127.0.0.1:10808",
                "error": f"SSL: UNEXPECTED_EOF_WHILE_READING token={TOKEN}",
                "socks_ready": False,
            }
        ),
        tunnel_profiles=SimpleNamespace(
            list_profiles=lambda: [
                {"id": 1, "name": "Main", "protocol": "vless",
                 "server_host": "h", "is_active": True, "last_status": "error"}
            ],
            disconnect=lambda: {"ok": True},
            connect_active=lambda: {"ok": True},
            import_many=lambda text, actor="": {"imported": 1},
        ),
        sessions=SimpleNamespace(
            health_report=lambda: [
                {"id": 3, "label": "owner", "status": "authorized",
                 "enabled": True, "needs_relogin": False, "last_error": ""}
            ]
        ),
        sub_bots=SimpleNamespace(
            list_bots=lambda: [
                {"account_id": 3, "username": "bot", "enabled": True,
                 "running": False, "ai_enabled": False,
                 "last_error": f"URLError {TOKEN}"}
            ]
        ),
        queue=SimpleNamespace(reap_stale_claims=lambda lease_seconds=600: 2),
        recheck_review_deliveries=_recheck,
        create_backup=lambda kind="manual": {"path": "/tmp/backup.enc", "size": 10},
        audit_rows=lambda limit=20: [],
    )
    return app


# ------------------------------------------------------------------- health
def test_health_report_never_carries_tokens_or_keys():
    app = _app()
    health = build_health(app)
    blob = json.dumps(health, ensure_ascii=False)
    assert TOKEN not in blob
    assert SECRET not in blob
    assert health["queue"]["pending"] == 17
    assert health["tunnel"]["running"] is False
    assert health["sessions"][0]["id"] == 3
    assert health["sub_bots"][0]["account_id"] == 3
    assert health["ai"]["model"] == "gpt-4o-mini"


def test_redact_masks_known_secret_shapes():
    assert TOKEN not in redact(f"failed {TOKEN}")
    assert SECRET not in redact(f"key {SECRET}")
    assert "[redacted]" in redact("api_key=abcd1234")


def test_health_survives_broken_services():
    app = _app()

    def boom():
        raise RuntimeError("db locked")

    app.status = boom
    app.sessions = SimpleNamespace(health_report=boom)
    app.sub_bots = SimpleNamespace(list_bots=boom)
    health = build_health(app)
    assert health["queue"]["pending"] == 0
    assert health["sessions"][0].get("error") == "RuntimeError"


# -------------------------------------------------------------------- tools
def test_tool_allowlist_refuses_unknown_names():
    app = _app()
    result = HealToolbox(app).run("rm_rf_everything", {})
    assert result["ok"] is False
    assert "مجاز نیست" in result["error"]
    assert app.state.rows == []


def test_every_advertised_tool_is_executable_and_audited():
    app = _app()
    toolbox = HealToolbox(app)
    names = {tool["function"]["name"] for tool in HEAL_TOOLS}
    assert {"tunnel_reconnect", "recheck_review", "backup_now", "prune"} <= names
    calls = {
        "health_snapshot": {},
        "tunnel_reconnect": {},
        "release_stuck_queue": {"lease_seconds": 900},
        "sessions_health": {},
        "backup_now": {},
        "recheck_review": {"limit": 5},
    }
    for name, args in calls.items():
        result = toolbox.run(name, args)
        assert result.get("ok") is True, (name, result)
    assert [row["action"] for row in app.state.rows] == [
        "ai_repair_health_snapshot",
        "ai_repair_tunnel_reconnect",
        "ai_repair_release_stuck_queue",
        "ai_repair_sessions_health",
        "ai_repair_backup_now",
        "ai_repair_recheck_review",
    ]
    assert all(row["actor"] == "ai-assistant" for row in app.state.rows)


def test_tunnel_import_audit_never_stores_the_config_text():
    app = _app()
    uri = "vless://uuid-secret@host:443?security=reality#name"
    result = HealToolbox(app).run("tunnel_import", {"uri": uri, "connect": False})
    assert result["ok"] is True
    blob = json.dumps(app.state.rows, ensure_ascii=False)
    assert "uuid-secret" not in blob
    assert "<" in blob and "chars>" in blob


def test_prune_is_dry_run_unless_apply_is_true(tmp_path, monkeypatch):
    app = _app(data_dir=tmp_path)
    seen: dict[str, bool] = {}

    class FakePruner:
        def __init__(self, db, media_dir=None):
            self.db = db

        def run(self, dry_run=True, **kwargs):
            seen["dry_run"] = dry_run
            return {"dry_run": dry_run, "deleted": {}}

    import mpp.core.prune as prune_module

    monkeypatch.setattr(prune_module, "Pruner", FakePruner)
    toolbox = HealToolbox(app)
    assert toolbox.run("prune", {})["ok"] is True
    assert seen["dry_run"] is True
    assert toolbox.run("prune", {"apply": True})["ok"] is True
    assert seen["dry_run"] is False


def test_tool_failure_is_reported_not_raised():
    app = _app()

    def boom(lease_seconds=600):
        raise RuntimeError("queue locked")

    app.queue = SimpleNamespace(reap_stale_claims=boom)
    result = HealToolbox(app).run("release_stuck_queue", {})
    assert result["ok"] is False
    assert "RuntimeError" in result["error"]
    assert app.state.rows[-1]["detail"]["ok"] is False


# --------------------------------------------------------------------- chat
def test_chat_explains_a_missing_key_instead_of_calling_the_model():
    app = _app(key=False, enabled=True)
    reply = HealerChat(app).ask("چرا ارسال‌ها متوقف شده؟")
    assert reply["ok"] is False
    assert "کلید API" in reply["answer"]
    assert app.ai.calls == []


def test_chat_explains_a_disabled_assistant():
    app = _app(enabled=False)
    reply = HealerChat(app).ask("این خطا را برطرف کن")
    assert reply["ok"] is False
    assert "خاموش" in reply["answer"]


def test_chat_runs_a_requested_repair_and_returns_the_answer():
    tool_call = {
        "id": "call-1",
        "type": "function",
        "function": {"name": "release_stuck_queue", "arguments": "{}"},
    }
    app = _app(
        replies=[
            AssistantReply(ok=True, tool_calls=(tool_call,), model="m"),
            AssistantReply(ok=True, text="صف آزاد شد.", model="m"),
        ]
    )
    reply = HealerChat(app).ask("صف گیرکرده را آزاد کن")
    assert reply["ok"] is True
    assert reply["answer"] == "صف آزاد شد."
    assert reply["actions"][0]["name"] == "release_stuck_queue"
    assert reply["actions"][0]["ok"] is True
    assert app.ai.calls[0]["tools"] is HEAL_TOOLS
    tool_messages = [m for m in app.ai.calls[1]["messages"] if m.get("role") == "tool"]
    assert tool_messages and "released" in tool_messages[0]["content"]
    assert app.state.rows[-1]["action"] == "ai_repair_release_stuck_queue"


def test_chat_reports_a_model_failure_without_raising():
    app = _app(replies=[AssistantReply(ok=False, error_code="RATE_LIMITED",
                                       error_text="slow down")])
    reply = HealerChat(app).ask("کمک")
    assert reply["ok"] is False
    assert reply["error_code"] == "RATE_LIMITED"
    assert "سهمیه" in reply["answer"]


# --------------------------------------------------------------- console api
def test_console_payload_exposes_only_masked_ai_settings(app):
    from mpp.dashboard import _console_payload

    app.sub_bots.start_enabled = lambda: 0
    payload = _console_payload(app)
    ai = payload["ai_assistant"]
    assert ai["api_key_present"] is False
    assert "api_key" not in ai
    assert ai["model_name"]


# -------------------------------------------------------- function calling
def _client(handler) -> AiAssistantClient:
    settings = SimpleNamespace(
        public=lambda: {"model_name": "m", "base_url": "https://x/v1"},
        api_key=lambda: "sk-local",
        proxy_url=lambda: "",
    )
    return AiAssistantClient(settings, transport=httpx.MockTransport(handler))


def test_client_parses_tool_calls_from_the_provider():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["tools"][0]["type"] == "function"
        assert payload["tool_choice"] == "auto"
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"content": "", "tool_calls": [
                    {"id": "1", "type": "function",
                     "function": {"name": "health_snapshot", "arguments": "{}"}}
                ]}}],
            },
        )

    reply = asyncio.run(_client(handler).complete([{"role": "user", "content": "x"}],
                                                  tools=HEAL_TOOLS))
    assert reply.ok is True
    assert reply.tool_calls[0]["function"]["name"] == "health_snapshot"
    assert reply.as_dict()["tools"] == ["health_snapshot"]


class ProxySettings:
    """Settings whose model route is a local tunnel listener."""

    def __init__(self, required: bool = False) -> None:
        self.required = required

    def public(self):
        return {"model_name": "m", "base_url": "https://x/v1"}

    def api_key(self):
        return "sk-local-key-value"

    def proxy_url(self):
        return "socks5://127.0.0.1:10808"

    def proxy_required(self):
        return self.required


def _ok_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, json={"model": "m", "choices": [{"message": {"content": "سالم"}}]}
    )


def test_dead_tunnel_falls_back_to_a_direct_call(monkeypatch):
    import mpp.ai.assistant as assistant_module

    monkeypatch.setattr(
        assistant_module, "proxy_status",
        lambda url, probe=False: SimpleNamespace(reachable=True, listener=url),
    )
    monkeypatch.setattr(
        HealToolbox, "__doc__", HealToolbox.__doc__, raising=False
    )
    calls: list[str] = []

    def fake_client(self, proxy=None):
        calls.append(proxy or "")
        if proxy:
            raise httpx.ReadTimeout("tunnel timed out")
        return httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler))

    monkeypatch.setattr(AiAssistantClient, "_client", fake_client)
    client = AiAssistantClient(ProxySettings())
    reply = asyncio.run(client.complete([{"role": "user", "content": "x"}]))
    assert reply.ok is True, reply.error_text
    assert calls == ["socks5://127.0.0.1:10808", ""]


def test_required_tunnel_never_falls_back(monkeypatch):
    import mpp.ai.assistant as assistant_module

    monkeypatch.setattr(
        assistant_module, "proxy_status",
        lambda url, probe=False: SimpleNamespace(reachable=True, listener=url),
    )
    calls: list[str] = []

    def fake_client(self, proxy=None):
        calls.append(proxy or "")
        raise httpx.ReadTimeout("tunnel timed out")

    monkeypatch.setattr(AiAssistantClient, "_client", fake_client)
    client = AiAssistantClient(ProxySettings(required=True))
    reply = asyncio.run(client.complete([{"role": "user", "content": "x"}]))
    assert reply.ok is False
    assert reply.error_code == "NETWORK_ERROR"
    assert calls == ["socks5://127.0.0.1:10808"]


def test_chat_turns_a_timeout_into_persian_guidance():
    app = _app(
        replies=[
            AssistantReply(
                ok=False, error_code="NETWORK_ERROR",
                error_text="ReadTimeout:  [tunnel]",
            )
        ]
    )
    reply = HealerChat(app).ask("سلام")
    assert reply["ok"] is False
    assert "مدل پاسخ نداد" in reply["answer"]
    assert "تونل" in reply["answer"]
    assert reply["error_code"] == "NETWORK_ERROR"


def test_reasoning_tokens_never_reach_the_user():
    from mpp.ai.assistant import _strip_reasoning

    assert _strip_reasoning(" thinkingscratch</think>سلام") == "سلام"
    assert _strip_reasoning(" thinkingscratch only") == "scratch only"
    assert _strip_reasoning("پاسخ نهایی") == "پاسخ نهایی"


def test_client_still_returns_plain_text_when_tools_are_ignored():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "m", "choices": [{"message": {"content": "سالم هستم"}}]},
        )

    reply = asyncio.run(_client(handler).complete([{"role": "user", "content": "x"}]))
    assert reply.ok is True
    assert reply.text == "سالم هستم"
    assert reply.tool_calls == ()
