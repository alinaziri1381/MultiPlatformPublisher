from __future__ import annotations

import asyncio
import random
from typing import TYPE_CHECKING

from ..core.platforms_result import PublishResult
from .base import BaseAdapter, PreflightResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..config import MockConfig
    from ..core.delivery_manager import SendRequest


class MockAdapter(BaseAdapter):
    """Full offline simulator: latency, FloodWait, failures and permission states."""

    platform = "mock"
    supports_forward = True

    def __init__(self, config: "MockConfig") -> None:
        super().__init__(True)
        self.config = config
        self._counter = 0
        self.albums_sent = 0

    async def preflight(self, destination_external_id: str, operation_type: str, has_caption: bool = False) -> PreflightResult:
        return PreflightResult(True)

    async def check_permission(self, destination_external_id: str) -> str:
        if destination_external_id.endswith(":denied"):
            return "denied"
        if destination_external_id.endswith(":unknown"):
            return "unknown"
        return "permitted"

    async def forward(self, request: "SendRequest") -> PublishResult:
        """Simulates a real forward (source attribution preserved)."""
        self._counter += 1
        await asyncio.sleep(max(0, self.config.latency_ms) / 1000.0)

        if self.config.flood_wait_after and self._counter >= self.config.flood_wait_after:
            return PublishResult(
                status="failed",
                error_code="FLOOD_WAIT",
                error_text="simulated FloodWait",
                retry_after=30,
            )

        if self.config.failure_rate and random.random() < self.config.failure_rate:
            return PublishResult(
                status="unknown_result",
                error_code="SIMULATED_TIMEOUT",
                error_text="simulated timeout after the forward was sent",
            )

        if len(request.source_message_ids) > 1:
            self.albums_sent += 1
            ids = ",".join(
                f"mock-fwd-{self._counter}-{index}"
                for index in range(len(request.source_message_ids))
            )
            return PublishResult(status="published", remote_id=ids)

        return PublishResult(status="published", remote_id=f"mock-fwd-{self._counter}")

    async def send(self, request: "SendRequest") -> PublishResult:
        self._counter += 1
        await asyncio.sleep(max(0, self.config.latency_ms) / 1000.0)

        if self.config.flood_wait_after and self._counter >= self.config.flood_wait_after:
            return PublishResult(
                status="failed",
                error_code="FLOOD_WAIT",
                error_text="simulated FloodWait",
                retry_after=30,
            )

        if self.config.failure_rate and random.random() < self.config.failure_rate:
            return PublishResult(
                status="unknown_result",
                error_code="SIMULATED_TIMEOUT",
                error_text="simulated timeout after the request was sent",
            )

        if len(request.media_paths) > 1:
            self.albums_sent += 1
            ids = ",".join(
                f"mock-{self._counter}-{index}"
                for index in range(len(request.media_paths))
            )
            return PublishResult(status="published", remote_id=ids)

        return PublishResult(status="published", remote_id=f"mock-{self._counter}")
