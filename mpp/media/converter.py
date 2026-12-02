from __future__ import annotations

import io
from dataclasses import dataclass

try:  # pragma: no cover - optional dependency
    from PIL import Image

    PIL_AVAILABLE = True
except Exception:  # noqa: BLE001 - Pillow is optional
    PIL_AVAILABLE = False


@dataclass(frozen=True)
class ImageInfo:
    width: int
    height: int
    format: str | None


def image_info(data: bytes) -> ImageInfo | None:
    if not PIL_AVAILABLE:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            return ImageInfo(width=img.width, height=img.height, format=img.format)
    except Exception:  # noqa: BLE001 - not an image
        return None


def resize_image(data: bytes, max_edge: int) -> bytes | None:
    """Resize so the longest edge is at most max_edge. Never upscales."""
    if not PIL_AVAILABLE:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = img.convert("RGB")
            width, height = img.size
            longest = max(width, height)
            if longest <= max_edge:
                return None
            scale = max_edge / longest
            new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
            img = img.resize(new_size, Image.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue()
    except Exception:  # noqa: BLE001
        return None
