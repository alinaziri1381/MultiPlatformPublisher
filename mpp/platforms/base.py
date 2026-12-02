from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..core.platforms_result import PublishResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..core.delivery_manager import SendRequest


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    code: str = ""
    reason: str = ""


class BaseAdapter(ABC):
    platform = "base"
    # True only for adapters that can re-post the ORIGINAL message with the
    # "Forwarded from <source>" attribution (real forward, not a copy).
    supports_forward = False

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    async def preflight(self, destination_external_id: str, operation_type: str, has_caption: bool = False) -> PreflightResult:
        if not self.enabled:
            return PreflightResult(False, "FEATURE_DISABLED", f"{self.platform} adapter is disabled")
        return PreflightResult(True)

    async def check_permission(self, destination_external_id: str) -> str:
        """Return 'permitted' | 'denied' | 'unknown'. Unknown is never enough."""
        return "unknown"

    async def forward(self, request: "SendRequest") -> PublishResult:
        """Re-post the original message with source attribution.

        Adapters that cannot do this advertise supports_forward=False; the
        delivery manager then falls back to `send` only for non-Telegram
        platforms (copying Telegram content without attribution is refused).
        """
        return PublishResult(
            status="needs_manager_review",
            error_code="FORWARD_UNSUPPORTED",
            error_text=f"{self.platform} adapter cannot forward the original message",
        )

    @abstractmethod
    async def send(self, request: "SendRequest") -> PublishResult:
        raise NotImplementedError
