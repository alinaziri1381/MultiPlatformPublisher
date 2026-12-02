"""Import shim: keeps `TelegramUserAdapter` importable without Telethon.

Importing the real module is safe (Telethon is imported lazily inside the
methods), so this module only re-exports it.
"""

from __future__ import annotations

from .user_adapter import TelegramUserAdapter

__all__ = ["TelegramUserAdapter"]
