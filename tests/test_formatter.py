from __future__ import annotations

from mpp.core import FormatRule, Formatter, MediaInfo


def test_short_text_ok():
    result = Formatter(FormatRule()).check("hello", [])
    assert result.ok


def test_caption_too_long_is_not_fixable():
    result = Formatter(FormatRule(max_caption_len=5)).check("123456", [])
    assert not result.ok
    assert result.violations[0].code == "CAPTION_TOO_LONG"
    assert result.violations[0].fixable is False


def test_media_caption_limit_applies():
    rule = FormatRule(max_caption_len=4096, max_media_caption_len=10)
    result = Formatter(rule).check("x" * 11, [MediaInfo(10, "image/png")])
    assert not result.ok
    assert result.violations[0].code == "CAPTION_TOO_LONG"


def test_file_too_large_is_fixable():
    rule = FormatRule(max_file_mb=1)
    result = Formatter(rule).check("", [MediaInfo(2 * 1024 * 1024, "image/png")])
    assert not result.ok
    assert result.violations[0].code == "FILE_TOO_LARGE"
    assert result.violations[0].fixable is True


def test_image_edge_limit_is_fixable():
    rule = FormatRule(max_image_edge=100)
    result = Formatter(rule).check("", [MediaInfo(1, "image/png", width=200, height=100)])
    assert not result.ok
    assert result.violations[0].code == "IMAGE_TOO_LARGE"


def test_mime_allowlist():
    rule = FormatRule(allowed_mime_types=("image/jpeg",))
    result = Formatter(rule).check("", [MediaInfo(1, "image/png")])
    assert not result.ok
    assert result.violations[0].code == "MIME_NOT_ALLOWED"
