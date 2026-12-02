"""Build the Windows application icon from the project logo.

Outputs (both are kept in sync, one for the repo/desktop shortcut and one that
PyInstaller bundles into the app):

    assets/app.png              512x512 PNG
    assets/app.ico              16/32/48/64/128/256 Windows icon
    mpp/admin/assets/app.png    bundled copy (packaging/mpp.spec ships this dir)
    mpp/admin/assets/app.ico    bundled copy

Usage:
    python scripts/build_icons.py                     # use logo.png or the assets logo
    python scripts/build_icons.py path/to/logo.png    # use a specific picture
    python scripts/build_icons.py --generate          # draw the fallback logo

The source picture is padded (never cropped) onto a #0B1120 square, so any logo
shape keeps its composition at every icon size.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 32, 48, 64, 128, 256)
CANVAS = 1024
PNG_SIZE = 512
BACKGROUND = (11, 17, 32)  # #0B1120
ACCENT = (6, 182, 212)  # #06B6D4
ACCENT_DARK = (13, 148, 190)

SOURCES = (
    ROOT / "logo.png",
    ROOT / "assets" / "logo.png",
    ROOT / "mpp" / "admin" / "assets" / "logo.png",
)


def draw_fallback_logo() -> Image.Image:
    """A clean navy/cyan mark: Telegram paper plane plus a forward arrow."""
    image = Image.new("RGBA", (CANVAS, CANVAS), BACKGROUND + (255,))
    draw = ImageDraw.Draw(image)

    # Hexagon frame with a vertical cyan gradient (same idea as the brand mark).
    cx, cy, radius = CANVAS / 2, CANVAS / 2, CANVAS * 0.42
    points = []
    for index in range(6):
        import math

        angle = math.radians(60 * index - 30)
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    for width, alpha in ((36, 90), (22, 180), (12, 255)):
        draw.line(points + [points[0]], fill=ACCENT + (alpha,), width=width, joint="curve")

    # Paper plane (Telegram) pointing up-right.
    plane = [
        (cx - 260, cy + 40),
        (cx + 250, cy - 210),
        (cx + 60, cy + 190),
        (cx - 10, cy + 60),
    ]
    draw.polygon(plane, fill=ACCENT + (255,))
    draw.polygon(
        [(cx - 10, cy + 60), (cx + 60, cy + 190), (cx + 130, cy + 40)],
        fill=ACCENT_DARK + (255,),
    )

    # Forward arrows on the left (speed lines + a solid arrow head).
    for offset in (-90, -30, 30):
        draw.line(
            [(cx - 400, cy + offset), (cx - 210, cy + offset)],
            fill=ACCENT + (200,),
            width=16,
        )
    draw.polygon(
        [(cx - 250, cy - 120), (cx - 150, cy - 70), (cx - 250, cy - 20)],
        fill=ACCENT + (255,),
    )
    return image


def load_source(explicit: str | None, generate: bool) -> Image.Image:
    if generate:
        return draw_fallback_logo()
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise SystemExit(f"source image not found: {path}")
        return Image.open(path).convert("RGBA")
    for candidate in SOURCES:
        if candidate.is_file():
            print(f"source: {candidate.relative_to(ROOT)}")
            return Image.open(candidate).convert("RGBA")
    print("no logo found: drawing the fallback mark")
    return draw_fallback_logo()


def square(image: Image.Image, size: int = CANVAS) -> Image.Image:
    """Pad (never crop) onto a square canvas with the brand background."""
    width, height = image.size
    scale = min(size / width, size / height)
    resized = image.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.LANCZOS,
    )
    canvas = Image.new("RGBA", (size, size), BACKGROUND + (255,))
    canvas.alpha_composite(resized, ((size - resized.width) // 2, (size - resized.height) // 2))
    return canvas


def write_outputs(image: Image.Image) -> None:
    base = square(image)
    targets = (ROOT / "assets", ROOT / "mpp" / "admin" / "assets")
    for folder in targets:
        folder.mkdir(parents=True, exist_ok=True)
        png = base.resize((PNG_SIZE, PNG_SIZE), Image.LANCZOS)
        png.save(folder / "app.png", format="PNG", optimize=True)
        # Pillow writes every requested frame into one standard .ico file.
        base.save(folder / "app.ico", format="ICO", sizes=[(s, s) for s in SIZES])
        print(
            f"wrote {folder.relative_to(ROOT)}/app.png "
            f"({PNG_SIZE}x{PNG_SIZE}) and app.ico ({', '.join(f'{s}x{s}' for s in SIZES)})"
        )


def main(argv: list[str]) -> int:
    generate = "--generate" in argv
    explicit = next((item for item in argv if not item.startswith("-")), None)
    write_outputs(load_source(explicit, generate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
