"""Deterministic image assets for the D1 transcripts."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import DEFAULT_ASSETS
from .content import IMAGE_LIBRARY, ImageSpec

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise FileNotFoundError("no usable bold TrueType font found")


def _draw(spec: ImageSpec) -> Image.Image:
    img = Image.new("RGB", (spec.width_px, spec.height_px), (255, 255, 255))
    d = ImageDraw.Draw(img)
    r, g, b = spec.colour
    w, h = spec.width_px, spec.height_px
    if spec.kind == "logo":
        d.rectangle((4, 4, w - 5, h - 5), outline=(r, g, b), width=8)
        d.ellipse((30, 30, w - 30, h - 30), outline=(r, g, b), width=6)
    elif spec.kind == "seal":
        d.ellipse((4, 4, w - 5, h - 5), outline=(r, g, b), width=8)
        d.ellipse((18, 18, w - 18, h - 18), outline=(r, g, b), width=3)
    elif spec.kind == "signature":
        d.line((10, h // 2, w - 10, h // 2), fill=(r, g, b), width=3)
        d.line((10, h // 3, w // 2, h - 20), fill=(r, g, b), width=4)
        d.line((w // 2, h - 20, w - 10, 15), fill=(r, g, b), width=4)
    elif spec.kind == "stamp":
        d.rectangle((6, 6, w - 6, h - 6), outline=(r, g, b), width=7)
        d.line((6, 6, w - 6, h - 6), fill=(r, g, b), width=4)
        d.line((6, h - 6, w - 6, 6), fill=(r, g, b), width=4)
    else:
        d.ellipse((6, 6, w - 6, h - 6), outline=(r, g, b), width=5)
        d.line((6, h // 2, w - 6, h // 2), fill=(r, g, b), width=3)

    label = spec.label
    font = _font(max(14, w // 6))
    box = d.textbbox((0, 0), label, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text(((w - tw) / 2, (h - th) / 2 - box[1]), label, font=font, fill=(r, g, b))
    return img


def ensure_assets(out_dir: Path = DEFAULT_ASSETS) -> dict[str, Path]:
    """Create the five library images if absent; return name -> path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for spec in IMAGE_LIBRARY:
        path = out_dir / f"{spec.name}.jpg"
        if not path.exists():
            _draw(spec).save(path, format="JPEG", quality=88, optimize=False, progressive=False)
        paths[spec.name] = path
    return paths
