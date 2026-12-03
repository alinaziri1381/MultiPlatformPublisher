from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, Any

from ..core.platforms_result import PublishResult
from .base import BaseAdapter, PreflightResult

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..config import InstagramConfig
    from ..core.delivery_manager import SendRequest


class InstagramAdapter(BaseAdapter):
    """Official Instagram Graph API adapter.

    Every publishing path (Feed, Reels, Stories) requires image_url/video_url
    on a public server. With Zero External Staging the adapter is blocked by
    policy, not by a missing endpoint. When the owner enables staging *and*
    supplies credentials, the documented two-step flow is used:

        POST /{ig-user-id}/media       -> creation_id
        POST /{ig-user-id}/media_publish with creation_id

    Stories use ``media_type=STORIES`` and carry no caption (the platform has
    no native caption field); the prepared 9:16 card already contains the text.
    """

    platform = "instagram"
    supports_story = True

    def __init__(self, config: "InstagramConfig") -> None:
        super().__init__(config.enabled)
        self.config = config

    # ------------------------------------------------------------- readiness
    def _configured(self) -> bool:
        return bool(
            self.config.access_token.strip()
            and self.config.ig_user_id.strip()
            and self.config.graph_base.strip()
        )

    def _graph_url(self, path: str) -> str:
        base = self.config.graph_base.rstrip("/")
        version = self.config.graph_version.strip().strip("/") or "v21.0"
        return f"{base}/{version}/{path.lstrip('/')}"

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = urllib.parse.urlencode(payload).encode("utf-8")
        request = urllib.request.Request(
            self._graph_url(path), data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = self._graph_url(path) + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    async def _wait_container(self, container_id: str) -> str:
        """Video containers finish asynchronously; poll a bounded number of times."""
        for _attempt in range(20):
            payload = await asyncio.to_thread(
                self._get, container_id,
                {"fields": "status_code,status", "access_token": self.config.access_token},
            )
            status = str(payload.get("status_code") or "").upper()
            if status == "FINISHED":
                return "FINISHED"
            if status in {"ERROR", "EXPIRED"}:
                raise RuntimeError(
                    f"Instagram container {container_id} is {status}: "
                    f"{payload.get('status') or ''}"
                )
            await asyncio.sleep(3)
        raise TimeoutError(f"Instagram container {container_id} was not ready in time")

    async def _publish_url(self, media_url: str, *, operation_type: str,
                           caption: str, is_video: bool) -> PublishResult:
        user_id = self.config.ig_user_id
        payload: dict[str, Any] = {
            "access_token": self.config.access_token,
        }
        if operation_type == "story":
            payload["media_type"] = "STORIES"
            payload["video_url" if is_video else "image_url"] = media_url
        else:
            payload["video_url" if is_video else "image_url"] = media_url
            if caption:
                payload["caption"] = caption[:2200]
            if is_video:
                payload["media_type"] = "REELS"
        try:
            created = await asyncio.to_thread(
                self._post, f"{user_id}/media", payload
            )
            container_id = str(created.get("id") or "")
            if not container_id:
                return PublishResult(
                    status="failed", error_code="INSTAGRAM_NO_CONTAINER",
                    error_text=json.dumps(created, ensure_ascii=False)[:500],
                )
            if is_video:
                await self._wait_container(container_id)
            published = await asyncio.to_thread(
                self._post, f"{user_id}/media_publish",
                {"creation_id": container_id,
                 "access_token": self.config.access_token},
            )
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            return PublishResult(
                status="failed" if exc.code < 500 else "unknown_result",
                error_code=f"INSTAGRAM_HTTP_{exc.code}",
                error_text=detail,
            )
        except TimeoutError as exc:
            return PublishResult(
                status="unknown_result", error_code="INSTAGRAM_VIDEO_TIMEOUT",
                error_text=str(exc),
            )
        except Exception as exc:  # noqa: BLE001 - ambiguous network failure
            return PublishResult(
                status="unknown_result", error_code="INSTAGRAM_EXCEPTION",
                error_text=f"{type(exc).__name__}: {exc}",
            )
        remote = str(published.get("id") or container_id)
        return PublishResult(status="published", remote_id=remote)

    # ------------------------------------------------------------ legacy API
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
        if not self._configured():
            return PreflightResult(
                False, "NOT_CONFIGURED",
                "Instagram access token and IG user id are required",
            )
        if operation_type not in {"story", "channel_post"}:
            return PreflightResult(False, "UNSUPPORTED_OPERATION",
                                   f"Instagram cannot publish '{operation_type}'")
        return PreflightResult(True)

    async def check_permission(self, destination_external_id: str) -> str:
        # The destination is the account itself; a configured token is the
        # only durable permission signal available before the wire.
        return "permitted" if self._configured() else "unknown"

    async def send(self, request: "SendRequest") -> PublishResult:
        if not self.enabled:
            return PublishResult(
                status="needs_manager_review", error_code="FEATURE_DISABLED",
                error_text="Instagram adapter is disabled",
            )
        if not self.config.allow_external_staging_url:
            return PublishResult(
                status="needs_manager_review",
                error_code="BLOCKED_BY_STORAGE_POLICY",
                error_text=(
                    "Instagram Graph API requires public image_url/video_url; "
                    "Zero External Staging forbids it"
                ),
            )
        if not self._configured():
            return PublishResult(
                status="needs_manager_review", error_code="NOT_CONFIGURED",
                error_text="Instagram access token and IG user id are required",
            )
        media_url = str(request.media_url or "").strip()
        if not media_url:
            return PublishResult(
                status="needs_manager_review", error_code="PUBLIC_URL_REQUIRED",
                error_text=(
                    "Instagram requires a public image_url/video_url; host the "
                    "prepared 9:16 asset and pass its URL (staging_base_url)"
                ),
            )
        if not media_url.startswith(("https://", "http://")):
            return PublishResult(
                status="needs_manager_review", error_code="INVALID_PUBLIC_URL",
                error_text="Instagram media URL must start with http(s)://",
            )
        if request.operation_type == "story" and (request.caption or "").strip():
            return PublishResult(
                status="needs_manager_review",
                error_code="STORY_CAPTION_NOT_SUPPORTED_NATIVELY",
                error_text="Instagram Stories have no native caption field",
            )
        mime = (request.mime_type or "").lower()
        is_video = mime.startswith("video/") or media_url.lower().endswith(
            (".mp4", ".mov", ".m4v")
        )
        return await self._publish_url(
            media_url,
            operation_type=request.operation_type,
            caption=(request.caption or "").strip(),
            is_video=is_video,
        )
