"""One-click xray install: only the binary member is extracted and tested."""

from __future__ import annotations

import io
import zipfile

from mpp.tunnel.core_install import install_xray


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


class _Response(io.BytesIO):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _opener(payload: bytes):
    def open_url(request, timeout=0):
        return _Response(payload)

    return open_url


def test_only_the_binary_member_is_installed(app):
    payload = _zip_bytes(
        {
            "README.md": b"readme",
            "../evil.exe": b"nope",
            "xray.exe": b"fake-binary",
        }
    )
    result = install_xray(
        app.config,
        url="http://127.0.0.1:9/xray.zip",
        opener=_opener(payload),
        probe=lambda binary: "Xray 25.1.1 (test)",
    )
    assert result["ok"] is True
    target = app.config.root / "tools" / "xray" / "xray.exe"
    assert target.read_bytes() == b"fake-binary"
    assert not (app.config.root / "evil.exe").exists()
    assert result["version"].startswith("Xray")
    assert result["path"] == str(target)


def test_archive_without_the_binary_fails_cleanly(app):
    payload = _zip_bytes({"README.md": b"readme"})
    result = install_xray(
        app.config,
        url="http://127.0.0.1:9/xray.zip",
        opener=_opener(payload),
        probe=lambda binary: "Xray",
    )
    assert result["ok"] is False
    assert "xray.exe" in result["error"]


def test_a_failing_binary_probe_does_not_replace_the_core(app):
    target = app.config.root / "tools" / "xray" / "xray.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"old")

    def broken_probe(binary):
        raise OSError("cannot execute")

    payload = _zip_bytes({"xray.exe": b"new"})
    result = install_xray(
        app.config,
        url="http://127.0.0.1:9/xray.zip",
        opener=_opener(payload),
        probe=broken_probe,
    )
    assert result["ok"] is False
    assert target.read_bytes() == b"old"


def test_a_non_https_remote_url_is_refused(app):
    result = install_xray(app.config, url="http://example.com/xray.zip")
    assert result["ok"] is False
    assert "https" in result["error"]


def test_a_cross_drive_move_still_installs_the_core(app, monkeypatch):
    """Windows cannot rename across drives: the temp download sits on C: while
    the project may live on E:, which is exactly how the real install failed."""
    from mpp.tunnel import core_install

    def refuse(_source, _target):
        raise OSError(17, "The system cannot move the file to a different disk drive")

    monkeypatch.setattr(core_install.os, "replace", refuse)
    payload = _zip_bytes({"xray.exe": b"core-bytes"})
    result = install_xray(
        app.config,
        url="http://127.0.0.1:9/xray.zip",
        opener=_opener(payload),
        probe=lambda binary: "Xray 25.1",
    )
    assert result["ok"] is True, result
    target = app.config.root / "tools" / "xray" / "xray.exe"
    assert target.read_bytes() == b"core-bytes"
