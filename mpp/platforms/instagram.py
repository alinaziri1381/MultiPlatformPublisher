from __future__ import annotations

from typing import TYPE_CHECKING

from ..core.platforms_result import PublishResult
from .base import BaseAdapter, PreflightResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..config import InstagramConfig
    from ..core.delivery_manager import SendRequest


class InstagramAdapter(BaseAdapter):
    """Official Instagram Graph API adapter.

    Every publishing path (Feed, Reels, Stories) requires image_url/video_url
    on a public server. With Zero External Staging the adapter is blocked by
    policy, not by a missing endpoint.
    """

    platform = "instagram"

    def __init__(self, config: "InstagramConfig") -> None:
        super().__init__(config.enabled)
        self.config = config

    async def preflight(self, destination_external_id: str, operation_type: str,
                        has_caption: bool = False) -> PreflightResult:
        if not self.enabled:
            return PreflightResult(False, "FEATURE_DISABLED", "Instagram adapter is disabled")
        if operation_type == "story" and has_caption:
            return PreflightResult(
                False,
                "STORY_CAPTION_NOT_SUPPORTED_NATIVELY",
                "Instagram Stories have no native caption field; text overlay is forbidden by policy",
            )
        if not self.config.allow_external_staging_url:
            return PreflightResult(
                False,
                "BLOCKED_BY_STORAGE_POLICY",
                "Instagram Graph API requires a public image_url/video_url; "
                "Zero External Staging forbids uploading media to a public server",
            )
        if operation_type == "story":
            return PreflightResult(
                False,
                "BLOCKED_BY_STORAGE_POLICY",
                "Instagram Stories require a public image_url/video_url",
            )
        return PreflightResult(False, "NOT_IMPLEMENTED", "Instagram publishing is not implemented")

    async def check_permission(self, destination_external_id: str) -> str:
        return "unknown"

    async def send(self, request: "SendRequest") -> PublishResult:
        return PublishResult(
            status="needs_manager_review",
            error_code="BLOCKED_BY_STORAGE_POLICY",
            error_text=(
                "Instagram Graph API requires public image_url/video_url; "
                "Zero External Staging forbids it"
            ),
        )
