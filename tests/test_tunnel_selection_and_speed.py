from __future__ import annotations

import asyncio
from types import SimpleNamespace

from mpp.admin.control_panel import ControlPanel
from mpp.platforms.telegram_bot import TelegramBotAdapter
from mpp.tunnel.profiles import TunnelProfileService

UUID = "11111111-1111-1111-1111-111111111111"


async def _noop(*_args, **_kwargs):
    return None


def _profiles(app, count: int) -> TunnelProfileService:
    service = TunnelProfileService(app.config, app.db, app.crypto, app.state)
    for index in range(count):
        service.save(
            f"cfg-{index + 1}",
            f"vless://{UUID}@10.0.0.{index + 1}:443?security=tls#cfg-{index + 1}",
            auto_connect=False,
            set_active=index == 0,
        )
    return service


def _panel(app):
    shown: dict = {}

    async def fake_show(chat_id, message_id, text, keyboard, **_kwargs):
        shown["text"] = text
        shown["keyboard"] = keyboard

    bot = SimpleNamespace(app=app, _answer=_noop, send=_noop)
    panel = ControlPanel(bot)
    panel._show = fake_show  # type: ignore[method-assign]
    return panel, shown


def _callbacks(shown) -> list[str]:
    return [
        button["callback_data"]
        for row in shown["keyboard"]["inline_keyboard"]
        for button in row
    ]


def test_tunnel_screen_offers_one_tap_connect_for_every_config(app):
    _profiles(app, 7)
    panel, shown = _panel(app)
    asyncio.run(panel._tunnel_view(1, 2, 0))

    callbacks = _callbacks(shown)
    # First page: five configs, each with its own direct connect button.
    for profile_id in range(1, 6):
        assert f"adm:tun:use:{profile_id}" in callbacks
    assert "adm:tun:pg:1" in callbacks
    assert "صفحهٔ 1 از 2" in shown["text"]


def test_tunnel_screen_reaches_configs_beyond_the_first_page(app):
    _profiles(app, 7)
    panel, shown = _panel(app)
    asyncio.run(panel._tunnel_view(1, 2, 1))

    callbacks = _callbacks(shown)
    assert "adm:tun:use:6" in callbacks and "adm:tun:use:7" in callbacks
    assert "adm:tun:pg:0" in callbacks
    assert "صفحهٔ 2 از 2" in shown["text"]


def test_menu_requests_fail_fast_while_long_polling_waits(monkeypatch):
    adapter = TelegramBotAdapter("123:AAbbCCddEEff", timeout=30)
    seen: list[int | None] = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self) -> bytes:
            return b'{"ok": true, "result": []}'

    def fake_open(_request, timeout=None):
        seen.append(timeout)
        return _Response()

    monkeypatch.setattr(adapter, "_open", fake_open)

    adapter._request("getMe")
    asyncio.run(adapter.get_updates(offset=0, timeout=25))

    # A tap must not hang for the full 30s send timeout on a dead tunnel...
    assert seen[0] == TelegramBotAdapter.QUICK_TIMEOUT
    # ...but getUpdates must outlive Telegram's 25s hold.
    assert seen[1] == 40


def test_tunnel_job_survives_a_failing_action(app):
    panel, shown = _panel(app)
    sent: list[str] = []

    async def fake_send(_chat_id, text, **_kwargs):
        sent.append(text)

    panel.bot = SimpleNamespace(app=app, _answer=_noop, send=fake_send)

    def boom():
        raise RuntimeError("core missing")

    asyncio.run(panel._run_tunnel_job(1, 2, boom, "اتصال", profile_id=None))
    assert sent and "انجام نشد" in sent[0]
    assert "شبکه، تونل" in shown["text"]
