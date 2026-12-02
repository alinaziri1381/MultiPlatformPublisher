from __future__ import annotations

from dataclasses import replace

from mpp.config import ProxyConfig
from mpp.tunnel.core import TunnelManager


def _config(config, **proxy):
    options = {
        "enabled": True,
        "required": True,
        "kind": "socks5",
        "host": "127.0.0.1",
        "socks_port": 10808,
        "http_port": 10809,
        "autostart": True,
    }
    options.update(proxy)
    return replace(config, proxy=ProxyConfig(**options))


def test_missing_core_explains_the_exact_path(config, monkeypatch):
    monkeypatch.setattr("mpp.tunnel.core.listener_ready", lambda *a, **k: False)
    status = TunnelManager(_config(config)).status()
    assert status["core_found"] is False
    assert status["telegram_ready"] is False
    assert status["http_required"] is False
    assert status["core_expected"][0].endswith("xray.exe")
    guidance = "\n".join(status["guidance"])
    assert "xray.exe" in guidance
    assert status["core_expected"][0] in guidance
    assert "پروفایل" in guidance


def test_socks_ready_does_not_report_http_as_a_failure(config, monkeypatch):
    monkeypatch.setattr(
        "mpp.tunnel.core.listener_ready",
        lambda host, port, timeout=0: int(port) == 10808,
    )
    status = TunnelManager(_config(config)).status()
    assert status["socks_ready"] is True
    assert status["http_ready"] is False
    assert status["telegram_ready"] is True
    guidance = "\n".join(status["guidance"])
    assert "SOCKS5" in guidance
    assert "خطا نیست" in guidance


def test_http_mode_reports_the_http_listener(config, monkeypatch):
    monkeypatch.setattr("mpp.tunnel.core.listener_ready", lambda *a, **k: False)
    status = TunnelManager(_config(config, kind="http")).status()
    assert status["http_required"] is True
    assert status["telegram_ready"] is False
    guidance = "\n".join(status["guidance"])
    assert "HTTP" in guidance


def test_installed_core_is_found(config, monkeypatch):
    core = config.root / "tools" / "xray" / "xray.exe"
    core.parent.mkdir(parents=True)
    core.write_bytes(b"stub")
    monkeypatch.setattr("mpp.tunnel.core.listener_ready", lambda *a, **k: False)
    status = TunnelManager(_config(config)).status()
    assert status["core_found"] is True
    assert status["core"] == "xray"
    assert "xray.exe" not in "\n".join(status["guidance"])


def test_disabled_tunnel_still_points_to_the_core(config, monkeypatch):
    monkeypatch.setattr("mpp.tunnel.core.listener_ready", lambda *a, **k: False)
    status = TunnelManager(_config(config, enabled=False)).status()
    guidance = "\n".join(status["guidance"])
    assert "غیرفعال" in guidance
    assert "xray.exe" in guidance
