"""Adapter contract: every engine answers the same five questions."""

from __future__ import annotations

import asyncio
import inspect

import pytest

from mpp.config import InstagramConfig, MockConfig
from mpp.platforms import MockAdapter
from mpp.platforms.contract import (
    BasePlatformAdapter,
    ContentPayload,
    DeliveryResult,
    ProcessedMedia,
    is_story_target,
)
from mpp.platforms.engines import (
    PLATFORM_ENGINES,
    InstagramPlatformAdapter,
    RubikaPlatformAdapter,
    TelegramPlatformAdapter,
    build_platform_adapters,
    register_engine,
)

CONTRACT = (
    "authenticate",
    "validate_destination",
    "transform_media",
    "publish",
    "get_health",
)


def _image(path):
    Image = pytest.importorskip("PIL.Image")
    Image.new("RGB", (640, 480), (40, 90, 160)).save(path)
    return path


def test_contract_is_abstract():
    with pytest.raises(TypeError):
        BasePlatformAdapter()  # type: ignore[abstract]


def test_every_engine_implements_the_whole_contract():
    assert set(PLATFORM_ENGINES) >= {"telegram", "instagram", "rubika"}
    for name, factory in PLATFORM_ENGINES.items():
        for method in CONTRACT:
            func = getattr(factory, method, None)
            assert func is not None, f"{name} misses {method}"
            assert getattr(func, "__isabstractmethod__", False) is False, name
            assert method in inspect.getsource(factory), name


def test_a_future_platform_is_only_a_registry_entry():
    class EitaaAdapter(BasePlatformAdapter):
        platform = "eitaa"

        def authenticate(self, account_config=None):
            return True

        def validate_destination(self, destination_id):
            return bool(destination_id)

        def transform_media(self, content, target_type):
            return ProcessedMedia(kind="text", text=content.text)

        async def publish(self, content, destination):
            return DeliveryResult.published("eitaa-1")

        def get_health(self):
            from mpp.platforms.contract import HealthStatus

            return HealthStatus(platform="eitaa", ok=True, authenticated=True)

    register_engine("eitaa", EitaaAdapter)
    try:
        assert PLATFORM_ENGINES["eitaa"] is EitaaAdapter
        engine = EitaaAdapter()
        result = asyncio.run(
            engine.publish(ProcessedMedia(text="سلام"), "c0")
        )
        assert result.ok and result.status == "published"
    finally:
        PLATFORM_ENGINES.pop("eitaa", None)


def test_story_target_spellings():
    assert is_story_target("story")
    assert is_story_target("9:16")
    assert not is_story_target("channel_post")


def test_telegram_engine_publishes_through_the_shared_transport():
    inner = MockAdapter(MockConfig(latency_ms=0))
    engine = TelegramPlatformAdapter(inner)
    content = ProcessedMedia(kind="text", text="سلام دنیا")
    result = asyncio.run(engine.publish(content, "@mock-channel"))
    assert result.ok is True
    assert result.status == "published"
    assert result.remote_id.startswith("mock-")


def test_telegram_destination_validation():
    engine = TelegramPlatformAdapter(None)
    assert engine.validate_destination("@my_channel")
    assert engine.validate_destination("-1001234567890")
    assert not engine.validate_destination("x")
    assert not engine.validate_destination("")


def test_telegram_story_transform_is_1080x1920(tmp_path):
    pytest.importorskip("PIL")
    source = _image(tmp_path / "photo.png")
    engine = TelegramPlatformAdapter(None)
    payload = ContentPayload.build(
        text="کپشن", media_paths=[source], mime_types=["image/png"],
        metadata={"temp_dir": str(tmp_path / "out")},
    )
    processed = engine.transform_media(payload, "story")
    assert processed.operation == "story"
    assert (processed.width, processed.height) == (1080, 1920)
    assert processed.is_visual
    assert processed.paths[0].exists()


def test_a_text_post_becomes_a_story_card(tmp_path):
    pytest.importorskip("PIL")
    engine = InstagramPlatformAdapter(InstagramConfig(enabled=True))
    payload = ContentPayload.build(
        text="خبر مهم: انتشار همزمان در سه پلتفرم", metadata={"temp_dir": str(tmp_path)}
    )
    processed = engine.transform_media(payload, "story")
    assert processed.operation == "story"
    assert (processed.width, processed.height) == (1080, 1920)
    assert processed.paths and processed.paths[0].suffix == ".jpg"


def test_instagram_needs_public_media_url():
    engine = InstagramPlatformAdapter(
        InstagramConfig(enabled=True),
        account_config={"access_token": "t", "ig_user_id": "123"},
    )
    assert engine.authenticate()
    content = ProcessedMedia(kind="image", width=1080, height=1920,
                             paths=(), operation="story")
    result = asyncio.run(engine.publish(content, "123"))
    assert result.ok is False
    assert result.error_code in {"BLOCKED_BY_STORAGE_POLICY", "STORY_NEEDS_MEDIA"}


def test_instagram_refuses_text_story():
    engine = InstagramPlatformAdapter(
        InstagramConfig(enabled=True),
        account_config={"access_token": "t", "ig_user_id": "123"},
    )
    result = asyncio.run(
        engine.publish(ProcessedMedia(kind="text", text="متن"), "123")
    )
    assert result.status == "needs_manager_review"
    assert result.error_code == "STORY_NEEDS_MEDIA"


def test_instagram_destination_validation_and_disabled_state():
    engine = InstagramPlatformAdapter(InstagramConfig(enabled=False))
    assert engine.validate_destination("me")
    assert engine.validate_destination("17841400000000000")
    assert not engine.validate_destination("@channel")
    result = asyncio.run(engine.publish(ProcessedMedia(kind="text"), "me"))
    assert result.error_code == "FEATURE_DISABLED"


def test_rubika_story_is_refused_explicitly():
    inner = MockAdapter(MockConfig(latency_ms=0))
    engine = RubikaPlatformAdapter(inner, enabled=True, token="tok")
    result = asyncio.run(
        engine.publish(
            ProcessedMedia(kind="image", width=1080, height=1920, operation="story"),
            "c0abcdef",
        )
    )
    assert result.ok is False
    assert result.error_code == "STORY_NOT_SUPPORTED"


def test_rubika_channel_post_uses_the_json_transport():
    inner = MockAdapter(MockConfig(latency_ms=0))
    engine = RubikaPlatformAdapter(inner, enabled=True, token="tok")
    result = asyncio.run(
        engine.publish(ProcessedMedia(kind="text", text="سلام"), "c0abcdef")
    )
    assert result.ok is True


def test_engine_health_reports_readiness():
    ready = TelegramPlatformAdapter(MockAdapter(MockConfig(latency_ms=0))).get_health()
    missing = TelegramPlatformAdapter(None).get_health()
    assert ready.ok and ready.authenticated
    assert not missing.ok
    assert missing.as_dict()["platform"] == "telegram"


def test_build_platform_adapters_registers_the_three_platforms(app):
    engines = build_platform_adapters(app.config, app.adapters)
    assert set(engines) >= {"telegram", "instagram", "rubika"}
    health = app.platform_health()
    assert {row["platform"] for row in health} >= {"telegram", "instagram", "rubika"}
