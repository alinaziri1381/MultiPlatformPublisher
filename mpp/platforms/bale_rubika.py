from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from ..core.platforms_result import PublishResult
from .base import BaseAdapter, PreflightResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..core.delivery_manager import SendRequest


class _JSONBotAdapter(BaseAdapter):
    """Small JSON Bot API client shared by Bale and Rubika."""

    platform = "generic"
    send_method = "sendMessage"

    def __init__(self, enabled: bool, token: str, base_url: str) -> None:
        super().__init__(enabled and bool(token))
        self.token = token
        self.base_url = base_url.rstrip("/")

    def _url(self) -> str:
        return self.base_url

    def _request(self, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self._url(), data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    async def preflight(self, destination_external_id: str, operation_type: str, has_caption: bool = False) -> PreflightResult:
        if not self.enabled:
            return PreflightResult(False, "FEATURE_DISABLED", f"{self.platform} adapter is disabled")
        if operation_type == "story":
            return PreflightResult(
                False, "STORY_NOT_SUPPORTED", f"{self.platform} has no public story API"
            )
        return PreflightResult(True)

    async def check_permission(self, destination_external_id: str) -> str:
        # The documented APIs do not expose a reliable permission query.
        # Fail closed: the manager must review before the first live send.
        return "unknown"

    async def send(self, request: "SendRequest") -> PublishResult:
        if request.operation_type == "story":
            return PublishResult(
                status="needs_manager_review",
                error_code="STORY_NOT_SUPPORTED",
                error_text=f"{self.platform} has no public story API",
            )
        if request.media_path is not None:
            return PublishResult(
                status="needs_manager_review",
                error_code="MEDIA_NOT_SUPPORTED",
                error_text=f"{self.platform} adapter supports text only in v1",
            )
        if not request.text.strip():
            return PublishResult(
                status="needs_manager_review",
                error_code="EMPTY_MESSAGE",
                error_text="cannot send an empty message",
            )
        try:
            payload = await asyncio.to_thread(
                self._request,
                {"chat_id": request.destination_external_id, "text": request.text},
            )
        except urllib.error.HTTPError as exc:
            return PublishResult(
                status="failed",
                error_code=f"{self.platform.upper()}_HTTP_{exc.code}",
                error_text=exc.read().decode("utf-8", "replace")[:500],
            )
        except Exception as exc:  # noqa: BLE001 - ambiguous network failure
            return PublishResult(
                status="unknown_result",
                error_code=f"{self.platform.upper()}_EXCEPTION",
                error_text=f"{type(exc).__name__}: {exc}",
            )
        return PublishResult(
            status="published",
            remote_id=str((payload.get("result") or {}).get("message_id", "")),
        )


class BaleAdapter(_JSONBotAdapter):
    platform = "bale"

    def __init__(self, enabled: bool = False, token: str = "") -> None:
        super().__init__(enabled, token, f"https://tapi.bale.ai/business/bot{token}/sendMessage")


class RubikaAdapter(_JSONBotAdapter):
    platform = "rubika"

    def __init__(self, enabled: bool = False, token: str = "") -> None:
        super().__init__(enabled, token, f"https://botapi.rubika.ir/v3/{token}/sendMessage")
