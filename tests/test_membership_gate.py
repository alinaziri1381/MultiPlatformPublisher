"""Every bot user must be a member of the official channel first."""

from __future__ import annotations

from mpp.membership import (
    GATE_TEXT,
    REQUIRED_CHANNEL_URL,
    MembershipGate,
    is_member,
)
from mpp.sub_bots import default_config, handle_update, load_config


class Recorder:
    def __init__(self, status: str = "member", *, ok: bool = True) -> None:
        self.status = status
        self.ok = ok
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, method, fields=None, files=None):
        self.calls.append((method, dict(fields or {})))
        if method == "getChatMember":
            return {"ok": self.ok, "result": {"status": self.status}}
        return {"ok": True, "result": []}

    def texts(self) -> list[str]:
        return [fields["text"] for method, fields in self.calls if method == "sendMessage"]


def test_membership_statuses():
    for status in ("creator", "administrator", "member"):
        assert is_member(Recorder(status), 7) is True
    for status in ("left", "kicked"):
        assert is_member(Recorder(status), 7) is False
    restricted = Recorder("restricted")
    restricted_calls = restricted

    def call(method, fields=None, files=None):
        if method == "getChatMember":
            return {"ok": True, "result": {"status": "restricted", "is_member": False}}
        return restricted_calls(method, fields, files)

    assert is_member(call, 7) is False


def test_api_failure_fails_open_and_is_not_cached():
    def boom(method, fields=None, files=None):
        raise RuntimeError("400: Bad Request: member list is inaccessible")

    gate = MembershipGate(boom)
    assert gate.check(7) is None
    assert gate.check(7) is None  # retried, never a sticky "blocked"


def test_start_is_gated_until_the_user_joins():
    config = default_config()
    assert config["require_membership"] is True

    blocked = Recorder("left")
    sent = handle_update(
        config,
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42, "first_name": "A"},
                     "text": "/start"}},
        blocked,
        gate=MembershipGate(blocked),
    )
    assert len(sent) == 1
    assert GATE_TEXT.splitlines()[0] in sent[0]["text"]
    markup = sent[0]["reply_markup"]
    urls = [cell.get("url") for row in markup["inline_keyboard"] for cell in row]
    assert REQUIRED_CHANNEL_URL in urls
    assert not any("خوش آمدید" in item["text"] for item in sent)

    joined = Recorder("member")
    sent = handle_update(
        config,
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42, "first_name": "A"},
                     "text": "/start"}},
        joined,
        gate=MembershipGate(joined),
    )
    assert "خوش آمدید" in sent[0]["text"]


def test_check_button_refreshes_the_cache_and_opens_the_menu():
    state = {"status": "left"}
    calls: list[tuple[str, dict]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {})))
        if method == "getChatMember":
            return {"ok": True, "result": {"status": state["status"]}}
        return {"ok": True, "result": []}

    gate = MembershipGate(call)
    assert gate.check(42) is False
    state["status"] = "member"  # joined after the first refusal

    handle_update(
        default_config(),
        {"callback_query": {"id": "cb", "from": {"id": 42},
                            "data": "join:check",
                            "message": {"chat": {"id": 5, "type": "private"}}}},
        call,
        gate=gate,
    )
    texts = [fields["text"] for method, fields in calls if method == "sendMessage"]
    assert texts and "منوی اصلی سامانه" in texts[-1]
    assert gate.check(42) is True


def test_a_disabled_gate_lets_everyone_through():
    config = default_config()
    config["require_membership"] = False
    recorder = Recorder("left")
    sent = handle_update(
        config,
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42, "first_name": "A"},
                     "text": "/start"}},
        recorder,
        gate=MembershipGate(recorder),
    )
    assert "خوش آمدید" in sent[0]["text"]
    assert "getChatMember" not in [method for method, _fields in recorder.calls]


def test_stored_configs_gain_the_gate_on_load():
    legacy = default_config()
    legacy.pop("require_membership")
    import json

    config, changed = load_config(json.dumps(legacy, ensure_ascii=False))
    assert config["require_membership"] is True
    assert changed is True
