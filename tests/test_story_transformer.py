"""9:16 story fitting and text→card rendering for every vertical target."""

from __future__ import annotations

import pytest

from mpp.media.transformer import (
    STORY_HEIGHT,
    STORY_WIDTH,
    fit_image_story,
    text_story_card,
    transform_for_story,
)

PIL = pytest.importorskip("PIL", reason="Pillow is optional")
Image = PIL.Image


def _image(path, size=(640, 480), color=(30, 120, 200)):
    Image.new("RGB", size, color).save(path)
    return path


def test_image_is_fitted_to_the_story_canvas(tmp_path):
    source = _image(tmp_path / "wide.png")
    asset = fit_image_story(source, tmp_path / "out")
    assert asset is not None
    assert (asset.width, asset.height) == (STORY_WIDTH, STORY_HEIGHT)
    with Image.open(asset.path) as image:
        assert image.size == (1080, 1920)
        assert image.format == "JPEG"


def test_tall_and_wide_sources_both_land_at_1080x1920(tmp_path):
    for index, size in enumerate(((300, 1200), (2000, 400), (1080, 1920))):
        source = _image(tmp_path / f"src-{index}.png", size=size)
        asset = fit_image_story(source, tmp_path / "out", background="gradient")
        assert asset is not None, size
        assert (asset.width, asset.height) == (1080, 1920)


def test_text_post_becomes_a_readable_card(tmp_path):
    asset = text_story_card(
        "انتشار همزمان محتوا در تلگرام، اینستاگرام و روبیکا\n"
        "Story card with mixed فارسی and English text.",
        tmp_path,
        title="خبر",
    )
    assert asset is not None
    assert (asset.width, asset.height) == (1080, 1920)
    assert asset.path.exists()
    assert asset.source_kind == "text"


def test_transform_prefers_media_over_text(tmp_path):
    source = _image(tmp_path / "photo.png")
    asset = transform_for_story(
        text="کپشن", media_paths=[source], mime_types=["image/png"],
        out_dir=tmp_path / "out",
    )
    assert asset is not None
    assert asset.source_kind == "image"
    assert (asset.width, asset.height) == (1080, 1920)


def test_text_only_post_falls_back_to_a_card(tmp_path):
    asset = transform_for_story(text="فقط متن", out_dir=tmp_path / "out")
    assert asset is not None
    assert asset.source_kind == "text"


def test_empty_content_produces_nothing(tmp_path):
    assert transform_for_story(out_dir=tmp_path / "out") is None
    assert transform_for_story(media_paths=[tmp_path / "missing.png"],
                               out_dir=tmp_path / "out") is None
