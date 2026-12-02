"""The publication-engine contract every platform implements.

The delivery engine (queue, retries, customer gate, permissions) is shared. A
platform only answers five questions, and nothing in the core knows the name of
any platform:

* ``authenticate(account_config)`` — can this account talk to the platform?
* ``validate_destination(destination_id)`` — is this a well-formed target?
* ``transform_media(content, target_type)`` — what exactly will be published?
* ``publish(media, destination)`` — send it, and classify the outcome.
* ``get_health()`` — is the engine ready right now?

Adding Eitaa or WhatsApp later means writing one subclass and registering it;
no import, branch or table in the core changes. The classes in
``mpp.platforms.engines`` are the three shipped implementations; the older
``BaseAdapter`` still owns the raw wire calls so the durable queue, retries and
error policy stay exactly as they were.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STORY_TARGETS = frozenset({"story", "stories", "9:16", "vertical", "portrait"})


def is_story_target(target_type: str) -> bool:
    """True for every spelling of a vertical/story target used by the panels."""
    return str(target_type or "").strip().lower() in STORY_TARGETS


@dataclass(frozen=True)
class ContentPayload:
    """One source post, platform-neutral.

    ``media_paths``/``mime_types`` are parallel tuples; a Telegram album keeps
    every item. ``metadata`` carries anything the source platform knew that a
    target may care about (source title, album flag, ...).
    """

    text: str = ""
    caption: str = ""
    media_paths: tuple[Path, ...] = ()
    mime_types: tuple[str, ...] = ()
    title: str = ""
    source_ref: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        *,
        text: str = "",
        caption: str = "",
        media_paths: Iterable[str | Path] = (),
        mime_types: Iterable[str] = (),
        title: str = "",
        source_ref: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ContentPayload:
        return cls(
            text=str(text or ""),
            caption=str(caption or ""),
            media_paths=tuple(Path(item) for item in media_paths),
            mime_types=tuple(str(item) for item in mime_types),
            title=str(title or ""),
            source_ref=str(source_ref or ""),
            metadata=dict(metadata or {}),
        )


@dataclass(frozen=True)
class ProcessedMedia:
    """The exact bytes/shape a target will receive.

    ``public_url`` is filled only when a platform requires a fetchable URL
    (Instagram media containers); a local-only pipeline leaves it empty and the
    adapter refuses with a reviewable error instead of pretending to publish.
    """

    paths: tuple[Path, ...] = ()
    mime_type: str = "text/plain"
    kind: str = "text"  # text | image | video | album
    width: int = 0
    height: int = 0
    text: str = ""
    caption: str = ""
    public_url: str = ""
    note: str = ""
    # What the engine will ask the platform to do: channel_post | story.
    operation: str = "channel_post"

    @property
    def is_visual(self) -> bool:
        return self.kind in {"image", "video", "album"} and bool(self.paths)

    @property
    def size_bytes(self) -> int:
        return sum(path.stat().st_size for path in self.paths if path.exists())

    def as_story_asset(self):
        """Bridge to the media transformer's ``StoryAsset`` shape."""
        from ..media.transformer import StoryAsset

        if not self.paths:
            return None
        return StoryAsset(
            path=self.paths[0],
            width=self.width or 1080,
            height=self.height or 1920,
            mime_type=self.mime_type,
            kind=self.kind,
            source_kind=self.note or self.kind,
        )


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome of one publish attempt, in the queue's own vocabulary."""

    ok: bool
    status: str = "published"
    remote_id: str = ""
    error_code: str = ""
    error_text: str = ""
    retry_after: int = 0

    @classmethod
    def published(cls, remote_id: str = "") -> DeliveryResult:
        return cls(ok=True, status="published", remote_id=str(remote_id or ""))

    @classmethod
    def failed(cls, code: str, text: str = "", *, retry_after: int = 0) -> DeliveryResult:
        return cls(
            ok=False,
            status="failed",
            error_code=str(code or "PUBLISH_FAILED"),
            error_text=str(text or ""),
            retry_after=int(retry_after or 0),
        )

    @classmethod
    def needs_review(cls, code: str, text: str = "") -> DeliveryResult:
        return cls(
            ok=False, status="needs_manager_review",
            error_code=str(code or "NEEDS_REVIEW"), error_text=str(text or ""),
        )

    @classmethod
    def from_publish_result(cls, result) -> DeliveryResult:
        status = str(getattr(result, "status", "") or "failed")
        error_code = str(getattr(result, "error_code", "") or "")
        if status in {"needs_manager_review", "needs_review"}:
            return cls(
                ok=False, status="needs_manager_review", error_code=error_code or "NEEDS_REVIEW",
                error_text=str(getattr(result, "error_text", "") or ""),
            )
        if status in {"failed", "stopped", "unknown_result"}:
            return cls(
                ok=False, status=status, error_code=error_code or "PUBLISH_FAILED",
                error_text=str(getattr(result, "error_text", "") or ""),
                retry_after=int(getattr(result, "retry_after", 0) or 0),
            )
        return cls(
            ok=status == "published", status=status,
            remote_id=str(getattr(result, "remote_id", "") or ""),
            error_code=error_code,
            error_text=str(getattr(result, "error_text", "") or ""),
            retry_after=int(getattr(result, "retry_after", 0) or 0),
        )


@dataclass(frozen=True)
class HealthStatus:
    platform: str
    ok: bool
    authenticated: bool = False
    detail: str = ""
    checked_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "ok": bool(self.ok),
            "authenticated": bool(self.authenticated),
            "detail": self.detail,
            "checked_at": self.checked_at,
        }


class BasePlatformAdapter(ABC):
    """Contract base class. Nothing platform-specific may leak into the core."""

    platform = "base"
    supports_story = False
    supports_media = False

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = bool(enabled)

    # ------------------------------------------------------------ contract
    @abstractmethod
    def authenticate(self, account_config: dict[str, Any] | None = None) -> bool:
        """Return True when the stored account can talk to the platform."""

    @abstractmethod
    def validate_destination(self, destination_id: str) -> bool:
        """Return True for a well-formed destination identifier."""

    @abstractmethod
    def transform_media(self, content: ContentPayload, target_type: str) -> ProcessedMedia:
        """Decide the exact shape the target receives (9:16 story, feed, text)."""

    @abstractmethod
    async def publish(self, content: ProcessedMedia, destination: str) -> DeliveryResult:
        """Publish once; classify the outcome for the shared queue."""

    @abstractmethod
    def get_health(self) -> HealthStatus:
        """Readiness of this engine right now (no network call)."""

    # -------------------------------------------------------------- helpers
    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return f"<{type(self).__name__} platform={self.platform} enabled={self.enabled}>"


__all__ = [
    "STORY_TARGETS",
    "BasePlatformAdapter",
    "ContentPayload",
    "DeliveryResult",
    "HealthStatus",
    "ProcessedMedia",
    "is_story_target",
]
