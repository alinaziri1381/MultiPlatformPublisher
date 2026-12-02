from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublishResult:
    status: str  # published | failed | needs_manager_review | unknown_result | stopped
    remote_id: str | None = None
    error_code: str | None = None
    error_text: str | None = None
    retry_after: int | None = None
