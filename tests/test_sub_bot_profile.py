"""A sub-bot wears the owner's profile: name, bio, about and picture."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mpp.branding import BRAND_AVATAR_DIR
from mpp.sub_bots import (
    DEFAULT_PROFILE,
    PROFILE_PHOTO_MAX_BYTES,
    SubBotError,
    SubBotService,
    default_config,
    validate_config,
)


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, method, fields=None, files=None):
        self.calls.append(
            {"method": method, "fields": dict(fields or {}), "files": files or []}
        )
        return {"ok": True, "result": True}

    def methods(self) -> list[str]:
        return [item["method"] for item in self.calls]

    def fields(self, method: str) -> dict:
        """Fields of the most recent call to ``method``."""
        return next(
            item["fields"]
            for item in reversed(self.calls)
            if item["method"] == method
        )


def _service(app, monkeypatch, recorder: Recorder) -> SubBotService:
    app.bots.verifier = lambda _token: {
        "ok": True, "username": "brand_bot", "id": "77",
    }
    service = SubBotService(app, transport=lambda _account: recorder)
    monkeypatch.setattr(service, "start", lambda _account_id: True)
    return service


def test_new_sub_bot_is_given_the_official_profile(app, monkeypatch):
    recorder = Recorder()
    service = _service(app, monkeypatch, recorder)
    service.create("دمو", "77:token")

    methods = recorder.methods()
    assert methods[:2] == ["setMyCommands", "deleteWebhook"]
    assert "setMyName" in methods
    assert "setMyShortDescription" in methods
    assert "setMyDescription" in methods
    # No photo configured: the shipped avatar is uploaded instead, so the bot
    # never keeps the picture its previous owner left in BotFather.
    assert "setMyProfilePhoto" in methods
    uploaded = next(
        item for item in recorder.calls if item["method"] == "setMyProfilePhoto"
    )
    avatar = uploaded["files"][0][1]
    assert avatar != "subbot-profile.jpg"
    assert (Path(app.config.data_dir) / BRAND_AVATAR_DIR / avatar).is_file()
    assert recorder.fields("setMyName")["name"] == DEFAULT_PROFILE["name"]
    assert (
        recorder.fields("setMyShortDescription")["short_description"]
        == DEFAULT_PROFILE["short"]
    )
    assert (
        recorder.fields("setMyDescription")["description"]
        == DEFAULT_PROFILE["description"]
    )

    stored = service.list_bots()[0]["config"]
    assert stored["profile"]["name"] == DEFAULT_PROFILE["name"]


def test_owner_profile_and_photo_are_written_onto_the_bot(app, monkeypatch, tmp_path):
    photo = tmp_path / "avatar.jpg"
    content = b"\xff\xd8\xff\xe0fake-jpeg"
    photo.write_bytes(content)

    recorder = Recorder()
    service = _service(app, monkeypatch, recorder)
    created = service.create("دمو", "77:token")

    config = service.list_bots()[0]["config"]
    config["profile"] = {
        "name": "فورواردر نمایشگاه علی",
        "short": "پخش آگهی خودرو در ۵۰ گروه",
        "description": "پروفایل رسمی نمایندگی",
        "photo": str(photo),
    }
    saved = service.save(created["account_id"], config)
    assert saved["ok"] is True
    assert saved["profile"]["applied"][-1] == "setMyProfilePhoto"

    assert recorder.fields("setMyName")["name"] == "فورواردر نمایشگاه علی"
    assert (
        recorder.fields("setMyShortDescription")["short_description"]
        == "پخش آگهی خودرو در ۵۰ گروه"
    )
    uploaded = next(
        item
        for item in reversed(recorder.calls)
        if item["method"] == "setMyProfilePhoto"
    )
    payload = json.loads(uploaded["fields"]["photo"])
    assert payload == {"type": "static", "photo": "attach://profile_photo"}
    assert len(uploaded["files"]) == 1
    name, filename, body, mime = uploaded["files"][0]
    assert name == "profile_photo" and filename == "avatar.jpg"
    assert body == content and mime == "image/jpeg"

    # The same profile can be re-applied without saving the menu again.
    reapplied = service.apply_profile(created["account_id"])
    assert reapplied["ok"] is True and len(reapplied["applied"]) == 1


def test_a_photo_telegram_cannot_take_is_reported(app, monkeypatch, tmp_path):
    png = tmp_path / "avatar.png"
    png.write_bytes(b"\x89PNG\r\n")

    recorder = Recorder()
    service = _service(app, monkeypatch, recorder)
    created = service.create("دمو", "77:token")

    config = service.list_bots()[0]["config"]
    config["profile"] = dict(config["profile"], photo=str(png))
    saved = service.save(created["account_id"], config)
    # The name, bio and about landed; only the picture is refused, and the save
    # reports it instead of claiming a fully applied profile.
    assert saved["ok"] is True
    assert "JPG" in saved["error"]
    assert "JPG" in saved["profile"]["photo_error"]
    assert "setMyProfilePhoto" not in saved["profile"]["applied"]


def test_validate_rejects_an_over_long_name_and_huge_photo_path():
    config = default_config()
    config["profile"] = dict(config["profile"], name="x" * 65)
    with pytest.raises(SubBotError) as error:
        validate_config(config)
    assert "نام ربات" in str(error.value)

    config = default_config()
    config["profile"] = dict(config["profile"], photo="p" * 1025)
    with pytest.raises(SubBotError):
        validate_config(config)


def test_photo_size_ceiling_is_five_megabytes():
    assert PROFILE_PHOTO_MAX_BYTES == 5 * 1024 * 1024
