"""One welcome for both bots: banner first, HTML text when the picture fails."""

from __future__ import annotations

from pathlib import Path

from mpp import branding


class Call:
    def __init__(self, *, photo_ok: bool = True) -> None:
        self.photo_ok = photo_ok
        self.calls: list[tuple[str, dict, list | None]] = []

    def __call__(self, method, fields=None, files=None):
        self.calls.append((method, dict(fields or {}), files))
        if method == "sendPhoto":
            if not self.photo_ok:
                return {"ok": False, "description": "wrong file identifier"}
            return {"ok": True, "result": {"message_id": 1, "photo": [
                {"file_id": "small", "width": 90},
                {"file_id": "big", "width": 1280},
            ]}}
        return {"ok": True, "result": {"message_id": 2}}


def _app_with_banner(app) -> Path:
    path = Path(app.config.data_dir) / "branding" / "welcome-banner.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    return path


def _drop_banner(app) -> None:
    """The install seeds the banner; these cases are about a missing one."""
    (Path(app.config.data_dir) / "branding" / "welcome-banner.jpg").unlink(
        missing_ok=True
    )


def test_no_banner_and_no_file_id_sends_nothing(app):
    _drop_banner(app)
    call = Call()
    delivered = branding.deliver_welcome(
        call, 5, app=app, key="test:none", markup={"inline_keyboard": []}
    )
    assert delivered is False
    assert call.calls == []


def test_a_refused_cached_file_id_is_a_plain_false(app):
    _drop_banner(app)
    call = Call(photo_ok=False)
    delivered = branding.deliver_welcome(
        call, 5, app=app, file_id="revoked", key="test:refused"
    )
    assert delivered is False
    assert [name for name, _fields, _files in call.calls] == ["sendPhoto"]
    assert call.calls[0][1]["photo"] == "revoked"


def test_the_upload_is_remembered_and_reused_without_multipart(app):
    banner = _app_with_banner(app)
    saved: list[tuple[str, str]] = []
    first = Call()
    assert branding.deliver_welcome(
        first, 5, app=app, save=lambda file_id, stamp: saved.append(
            (file_id, stamp)
        ), key="test:reuse",
    ) is True
    upload = first.calls[0]
    assert upload[2] and upload[2][0][0] == "photo"
    assert saved == [("big", branding.banner_stamp(str(banner)))]

    second = Call()
    assert branding.deliver_welcome(second, 5, app=app, key="test:reuse") is True
    photo = second.calls[0]
    assert photo[1]["photo"] == "big"
    assert photo[1]["parse_mode"] == "HTML"
    assert photo[2] is None


def test_a_refusal_falls_back_to_a_plain_message(app):
    """The sub-bot sends the same HTML as text; the greeting is never lost."""
    from mpp.sub_bots import default_config, handle_update

    config = default_config()
    calls: list[tuple[str, dict]] = []

    def call(method, fields=None, files=None):
        calls.append((method, dict(fields or {})))
        if method == "sendPhoto":
            return {"ok": False, "description": "Bad Request: wrong file_id"}
        return {"ok": True, "result": {"message_id": 9}}

    handle_update(
        config,
        {"message": {"chat": {"id": 5, "type": "private"},
                     "from": {"id": 42}, "text": "/start"}},
        call,
        app=app,
    )
    text = next(fields for name, fields in calls if name == "sendMessage")
    assert text["parse_mode"] == "HTML"
    assert text["text"] == config["welcome"]
    # The links travel inside the text, so a missing picture loses nothing.
    assert "https://t.me/atuoforw" in text["text"]
    assert branding.SUPPORT_URL in text["text"]


def test_a_refused_html_message_is_still_readable(app):
    """No raw <b>/<a> tags ever reach a customer, even on a parse error."""
    from mpp.sub_bots import DEFAULT_WELCOME, default_config, handle_update

    calls: list[tuple[str, dict]] = []

    def call(method, fields=None, files=None):
        fields = dict(fields or {})
        calls.append((method, fields))
        if fields.get("parse_mode"):
            raise RuntimeError("Bad Request: can't parse entities")
        return {"ok": True, "result": {"message_id": 1}}

    handle_update(
        default_config(),
        {"message": {"chat": {"id": 5}, "from": {"id": 42}, "text": "/start"}},
        call,
    )
    plain = next(
        fields
        for method, fields in reversed(calls)
        if method == "sendMessage" and "خوش آمدید" in fields.get("text", "")
    )
    assert "parse_mode" not in plain
    assert "<" not in plain["text"] and "</b>" not in plain["text"]
    assert plain["text"] == branding.plain_text(DEFAULT_WELCOME)
    assert "https://t.me/atuoforw" in plain["text"] or "کانال رسمی" in plain["text"]


def test_the_shipped_files_are_seeded_once_and_never_overwritten(tmp_path):
    copied = branding.ensure_brand_assets(tmp_path)
    banner = tmp_path / "branding" / "welcome-banner.jpg"
    avatar = tmp_path / "branding" / "subbot-profile.jpg"
    assert "welcome-banner.jpg" in copied and "subbot-profile.jpg" in copied
    assert banner.is_file() and avatar.is_file()

    banner.write_bytes(b"owner-replaced")
    assert branding.ensure_brand_assets(tmp_path) == []
    assert banner.read_bytes() == b"owner-replaced"
