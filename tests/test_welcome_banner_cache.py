"""The welcome banner uploads once per bot; later /start calls reuse file_id."""

from __future__ import annotations

from pathlib import Path

from mpp.sub_bots import default_config, handle_update


def _start(app, call, config, saver=None):
    return handle_update(
        config,
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42, "first_name": "A"},
                     "text": "/start"}},
        call,
        app=app,
        save_welcome_photo=saver,
    )


def _banner(app) -> Path:
    path = Path(app.config.data_dir) / "branding" / "welcome-banner.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    return path


def test_first_start_uploads_and_remembers_the_file_id(app):
    banner = _banner(app)
    calls: list[tuple[str, dict, list | None]] = []
    saved: list[tuple[str, str]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {}), files))
        if method == "sendPhoto" and files:
            return {"ok": True, "result": {"photo": [
                {"file_id": "small", "width": 90},
                {"file_id": "big", "width": 1280},
            ]}}
        return {"ok": True, "result": []}

    _start(app, call, default_config(),
           saver=lambda file_id, stamp: saved.append((file_id, stamp)))

    upload = next(c for c in calls if c[0] == "sendPhoto")
    assert upload[2] and upload[2][0][0] == "photo"
    assert saved == [("big", str(int(banner.stat().st_mtime)))]


def test_later_starts_reuse_the_cached_file_id_without_uploading(app):
    banner = _banner(app)
    config = default_config()
    config["welcome_photo_file_id"] = "cached-file-id"
    config["welcome_photo_stamp"] = str(int(banner.stat().st_mtime))
    calls: list[tuple[str, dict, list | None]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {}), files))
        return {"ok": True, "result": []}

    _start(app, call, config)

    photo = next(c for c in calls if c[0] == "sendPhoto")
    assert photo[1]["photo"] == "cached-file-id"
    assert "caption" in photo[1] and photo[1]["parse_mode"] == "HTML"
    assert photo[2] is None  # no multipart upload


def test_replaced_banner_invalidates_the_cached_file_id(app):
    banner = _banner(app)
    config = default_config()
    config["welcome_photo_file_id"] = "stale-id"
    config["welcome_photo_stamp"] = "1"  # a banner from long ago
    calls: list[tuple[str, dict, list | None]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {}), files))
        return {"ok": True, "result": []}

    _start(app, call, config)
    photo = next(c for c in calls if c[0] == "sendPhoto")
    assert photo[1].get("photo") in (None, "")
    assert photo[2] and photo[2][0][0] == "photo"
    assert banner.exists()


def test_cached_file_id_still_works_when_the_file_is_gone(app):
    # The shipped banner is seeded next to the database; this case is about an
    # owner who deleted it while the bot still holds Telegram's file_id.
    (Path(app.config.data_dir) / "branding" / "welcome-banner.jpg").unlink(
        missing_ok=True
    )
    config = default_config()
    config["welcome_photo_file_id"] = "cached-file-id"
    calls: list[tuple[str, dict, list | None]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {}), files))
        return {"ok": True, "result": []}

    _start(app, call, config)
    photo = next(c for c in calls if c[0] == "sendPhoto")
    assert photo[1]["photo"] == "cached-file-id"
    assert photo[2] is None
