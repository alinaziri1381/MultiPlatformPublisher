from __future__ import annotations

import asyncio
import json

from mpp.core import SendRequest
from mpp.platforms import TelegramBotAdapter


def test_album_uses_send_media_group(tmp_path, monkeypatch):
    paths = []
    for index in range(3):
        path = tmp_path / f"img{index}.jpg"
        path.write_bytes(b"jpeg-bytes")
        paths.append(path)

    captured: dict = {}

    def fake_request(method, fields=None, files=None):
        captured["method"] = method
        captured["fields"] = fields
        captured["files"] = files
        return {"ok": True, "result": [{"message_id": 10}, {"message_id": 11}, {"message_id": 12}]}

    adapter = TelegramBotAdapter("token")
    monkeypatch.setattr(adapter, "_request", fake_request)

    request = SendRequest(
        text="album",
        caption="album caption",
        media_path=paths[0],
        mime_type="image/jpeg",
        destination_platform="telegram",
        destination_external_id="@channel",
        operation_type="channel_post",
        media_paths=tuple(paths),
        media_mime_types=("image/jpeg", "image/jpeg", "image/jpeg"),
    )
    result = asyncio.run(adapter.send(request))

    assert result.status == "published"
    assert result.remote_id == "10,11,12"
    assert captured["method"] == "sendMediaGroup"
    media = json.loads(captured["fields"]["media"])
    assert len(media) == 3
    assert media[0]["caption"] == "album caption"
    assert len(captured["files"]) == 3


def test_mixed_media_falls_back_to_single(tmp_path, monkeypatch):
    image = tmp_path / "a.jpg"
    image.write_bytes(b"jpg")
    document = tmp_path / "b.pdf"
    document.write_bytes(b"pdf")

    captured: dict = {}

    def fake_request(method, fields=None, files=None):
        captured["method"] = method
        return {"ok": True, "result": {"message_id": 1}}

    adapter = TelegramBotAdapter("token")
    monkeypatch.setattr(adapter, "_request", fake_request)

    request = SendRequest(
        text="mixed",
        caption="",
        media_path=image,
        mime_type="image/jpeg",
        destination_platform="telegram",
        destination_external_id="@channel",
        operation_type="channel_post",
        media_paths=(image, document),
        media_mime_types=("image/jpeg", "application/pdf"),
    )
    result = asyncio.run(adapter.send(request))
    assert result.status == "published"
    assert captured["method"] == "sendPhoto"
