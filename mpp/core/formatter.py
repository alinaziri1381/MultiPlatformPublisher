from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MediaInfo:
    size_bytes: int
    mime_type: str
    width: int = 0
    height: int = 0


@dataclass(frozen=True)
class FormatRule:
    max_caption_len: int = 4096
    max_media_caption_len: int = 1024
    max_image_edge: int = 10000
    max_file_mb: int = 20
    max_album_items: int = 10
    allowed_mime_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    fixable: bool


@dataclass
class FormatResult:
    ok: bool
    violations: list[Violation] = field(default_factory=list)


DEFAULT_RULES: dict[str, FormatRule] = {
    "mock": FormatRule(
        max_caption_len=4096, max_media_caption_len=1024,
        max_image_edge=10000, max_file_mb=50,
    ),
    "telegram": FormatRule(
        max_caption_len=4096, max_media_caption_len=1024,
        max_image_edge=10000, max_file_mb=20,
    ),
    "instagram": FormatRule(
        max_caption_len=2200, max_media_caption_len=2200,
        max_image_edge=10000, max_file_mb=8, allowed_mime_types=("image/jpeg",),
    ),
    "bale": FormatRule(
        max_caption_len=4096, max_media_caption_len=1024,
        max_image_edge=10000, max_file_mb=20,
    ),
    "rubika": FormatRule(
        max_caption_len=4096, max_media_caption_len=1024,
        max_image_edge=10000, max_file_mb=20,
    ),
}


def rule_for(platform: str) -> FormatRule:
    return DEFAULT_RULES.get(platform, FormatRule())


class Formatter:
    """Validates content against destination limits without changing meaning."""

    def __init__(self, rule: FormatRule | None = None) -> None:
        self.rule = rule or FormatRule()

    def check(self, text: str, media: list[MediaInfo]) -> FormatResult:
        violations: list[Violation] = []

        if len(text) > self.rule.max_caption_len:
            violations.append(
                Violation(
                    code="CAPTION_TOO_LONG",
                    message=(
                        f"caption is {len(text)} chars, limit is {self.rule.max_caption_len}; "
                        "silent truncation is not allowed"
                    ),
                    fixable=False,
                )
            )

        if media and len(text) > self.rule.max_media_caption_len:
            violations.append(
                Violation(
                    code="CAPTION_TOO_LONG",
                    message=(
                        f"media caption is {len(text)} chars, limit is "
                        f"{self.rule.max_media_caption_len}; silent truncation is not allowed"
                    ),
                    fixable=False,
                )
            )

        if len(media) > self.rule.max_album_items:
            violations.append(
                Violation(
                    code="ALBUM_TOO_LARGE",
                    message=(
                        f"album has {len(media)} items, limit is "
                        f"{self.rule.max_album_items}"
                    ),
                    fixable=False,
                )
            )

        for index, item in enumerate(media):
            limit_mb = self.rule.max_file_mb
            if item.mime_type.startswith("image/"):
                # Bot API photos are capped at 10 MB; documents can be larger.
                limit_mb = min(limit_mb, 10)
            if item.size_bytes > limit_mb * 1024 * 1024:
                violations.append(
                    Violation(
                        code="FILE_TOO_LARGE",
                        message=(
                            f"media #{index}: {item.size_bytes} bytes, "
                            f"limit {limit_mb} MB"
                        ),
                        fixable=True,
                    )
                )
            if item.width and item.height:
                longest = max(item.width, item.height)
                if longest > self.rule.max_image_edge:
                    violations.append(
                        Violation(
                            code="IMAGE_TOO_LARGE",
                            message=(
                                f"media #{index}: {item.width}x{item.height}, "
                                f"longest edge limit {self.rule.max_image_edge}"
                            ),
                            fixable=True,
                        )
                    )
            if self.rule.allowed_mime_types and item.mime_type not in self.rule.allowed_mime_types:
                violations.append(
                    Violation(
                        code="MIME_NOT_ALLOWED",
                        message=(
                            f"media #{index}: mime {item.mime_type} not in "
                            f"{list(self.rule.allowed_mime_types)}"
                        ),
                        fixable=False,
                    )
                )

        return FormatResult(ok=not violations, violations=violations)
