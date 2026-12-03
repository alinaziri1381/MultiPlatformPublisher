from __future__ import annotations

import os

from ..config import AppConfig
from ..security import CryptoBox
from .base import BaseAdapter, PreflightResult
from .bale_rubika import BaleAdapter, RubikaAdapter
from .contract import (
    BasePlatformAdapter,
    ContentPayload,
    DeliveryResult,
    HealthStatus,
    ProcessedMedia,
    is_story_target,
)
from .engines import (
    PLATFORM_ENGINES,
    InstagramPlatformAdapter,
    RubikaPlatformAdapter,
    TelegramPlatformAdapter,
    build_platform_adapters,
    register_engine,
)
from .instagram import InstagramAdapter
from .mock import MockAdapter
from .telegram.telegram_user_adapter_alias import TelegramUserAdapter  # noqa: F401
from .telegram_bot import TelegramAPIError, TelegramBotAdapter

__all__ = [
    "BaseAdapter",
    "BasePlatformAdapter",
    "PreflightResult",
    "ContentPayload",
    "ProcessedMedia",
    "DeliveryResult",
    "HealthStatus",
    "is_story_target",
    "MockAdapter",
    "TelegramBotAdapter",
    "TelegramAPIError",
    "TelegramUserAdapter",
    "InstagramAdapter",
    "BaleAdapter",
    "RubikaAdapter",
    "TelegramPlatformAdapter",
    "InstagramPlatformAdapter",
    "RubikaPlatformAdapter",
    "PLATFORM_ENGINES",
    "register_engine",
    "build_adapters",
    "build_platform_adapters",
]


def build_adapters(config: AppConfig, crypto: CryptoBox | None = None,
                   db=None, bot_token: str | None = None) -> dict[str, BaseAdapter]:
    adapters: dict[str, BaseAdapter] = {}

    if config.mock_mode:
        adapters["mock"] = MockAdapter(config.mock)

    proxy = getattr(config, "proxy", None)
    require_proxy = bool(proxy is not None and proxy.enabled and proxy.required)
    token = bot_token or config.telegram.bot_token
    if config.telegram.bot_enabled and token:
        bot = TelegramBotAdapter(
            token,
            config.telegram.api_base,
            proxy_url=config.telegram.proxy_url,
            require_proxy=require_proxy,
            proxy_host=getattr(proxy, "host", "127.0.0.1"),
            proxy_port=getattr(proxy, "socks_port", 10808)
            if getattr(proxy, "kind", "socks5") == "socks5"
            else getattr(proxy, "http_port", 10809),
        )
        adapters["telegram:bot"] = bot
        adapters.setdefault("telegram", bot)

    # Personal account (Telethon): only when api_id/api_hash and an authorized
    # session file exist. Destinations assigned to a kind="user" account are
    # sent by this adapter instead of a bot.
    from .telegram.user_adapter import build_user_adapter

    user_adapter = build_user_adapter(config)
    if user_adapter is not None:
        adapters["telegram:user"] = user_adapter
        adapters.setdefault("telegram", user_adapter)

    adapters["instagram"] = InstagramAdapter(config.instagram)
    adapters["bale"] = BaleAdapter(config.bale_enabled, os.environ.get("MPP_BALE_TOKEN", ""))
    adapters["rubika"] = RubikaAdapter(config.rubika_enabled, os.environ.get("MPP_RUBIKA_TOKEN", ""))
    return adapters
