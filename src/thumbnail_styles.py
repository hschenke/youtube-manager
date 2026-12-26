"""High-CTR thumbnail style presets and typography drawing helpers."""

import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.thumbnail_compose import (
    FONTS_DIR,
    STROKE_RGB,
    THUMB_SIZE,
    CalloutArrow,
    compose_collage,
    draw_callout_arrow,
)

__all__ = [
    "STYLE_PRESETS",
    "THUMB_SIZE",
    "CalloutArrow",
    "StylePreset",
    "compose_collage",
    "draw_badge",
    "draw_callout_arrow",
    "draw_headline",
    "draw_subtitle_pill",
    "fit_headline_font",
    "load_font",
    "pick_style_for_spec",
]

_ARIBLK = FONTS_DIR / "ariblk.ttf"
_IMPACT = FONTS_DIR / "impact.ttf"
_SEGOE_BLK = FONTS_DIR / "seguibl.ttf"
_SEGOE_BLK_IT = FONTS_DIR / "seguibli.ttf"
_SEGOE_BOLD = FONTS_DIR / "segoeuib.ttf"
_ARIAL_BOLD = FONTS_DIR / "arialbd.ttf"
_SUB_FONTS = (_SEGOE_BOLD, _ARIAL_BOLD)


@dataclass(frozen=True)
class StylePreset:
    """Typography and accent palette for a thumbnail style."""

    name: str
    headline_fonts: tuple[Path, ...]
    subtitle_fonts: tuple[Path, ...]
    headline_rgb: tuple[int, int, int]
    pill_fill_rgb: tuple[int, int, int]
    pill_text_rgb: tuple[int, int, int]
    badge_accent_rgb: tuple[int, int, int]


STYLE_PRESETS: dict[str, StylePreset] = {
    "gold_cinema": StylePreset(
        name="gold_cinema",
        headline_fonts=(_ARIBLK, _IMPACT, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 255, 255),
        pill_fill_rgb=(255, 200, 15),
        pill_text_rgb=(12, 16, 24),
        badge_accent_rgb=(255, 200, 15),
    ),
    "sunset_amber": StylePreset(
        name="sunset_amber",
        headline_fonts=(_IMPACT, _ARIBLK, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 214, 51),
        pill_fill_rgb=(230, 57, 70),
        pill_text_rgb=(255, 255, 255),
        badge_accent_rgb=(255, 214, 51),
    ),
    "ocean_cyan": StylePreset(
        name="ocean_cyan",
        headline_fonts=(_SEGOE_BLK, _ARIBLK, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 255, 255),
        pill_fill_rgb=(0, 212, 255),
        pill_text_rgb=(10, 18, 28),
        badge_accent_rgb=(0, 212, 255),
    ),
    "action_italic": StylePreset(
        name="action_italic",
        headline_fonts=(_SEGOE_BLK_IT, _IMPACT, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 224, 46),
        pill_fill_rgb=(255, 255, 255),
        pill_text_rgb=(12, 16, 24),
        badge_accent_rgb=(255, 224, 46),
    ),
    "emerald_nature": StylePreset(
        name="emerald_nature",
        headline_fonts=(_ARIBLK, _SEGOE_BLK, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 255, 255),
        pill_fill_rgb=(46, 229, 157),
        pill_text_rgb=(10, 20, 16),
        badge_accent_rgb=(46, 229, 157),
    ),
    "neon_night": StylePreset(
        name="neon_night",
        headline_fonts=(_IMPACT, _ARIBLK, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 244, 194),
        pill_fill_rgb=(255, 46, 136),
        pill_text_rgb=(255, 255, 255),
        badge_accent_rgb=(255, 110, 180),
    ),
    "coral_breeze": StylePreset(
        name="coral_breeze",
        headline_fonts=(_SEGOE_BLK, _IMPACT, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(255, 128, 102),
        pill_fill_rgb=(12, 34, 58),
        pill_text_rgb=(255, 255, 255),
        badge_accent_rgb=(255, 128, 102),
    ),
    "sky_bold": StylePreset(
        name="sky_bold",
        headline_fonts=(_IMPACT, _SEGOE_BLK, _ARIAL_BOLD),
        subtitle_fonts=_SUB_FONTS,
        headline_rgb=(125, 232, 255),
        pill_fill_rgb=(255, 255, 255),
        pill_text_rgb=(10, 22, 38),
        badge_accent_rgb=(125, 232, 255),
    ),
}

_DAY_ROTATION = (
    "gold_cinema",
    "sunset_amber",
    "ocean_cyan",
    "action_italic",
    "emerald_nature",
    "coral_breeze",
    "sky_bold",
)
_THEME_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("neon_night", ("night", "firework", "pink", "neon", "midnight", "new year", "silvester")),
    ("sunset_amber", ("sunset", "sunrise", "dune", "desert", "golden", "glow")),
    ("action_italic", ("wave", "surf", "roadtrip", "chase", "scooter", "bridge", "crash", "drive")),
    ("ocean_cyan", ("beach", "lagoon", "sea", "coast", "bay", "dolphin", "island", "port")),
    ("emerald_nature", ("waterfall", "forest", "vineyard", "golf", "park", "green", "jungle")),
)
_LANDMARK_KEYWORDS = ("castle", "schloss", "fortress", "ruin", "tower", "stadium", "circus")


def pick_style_for_spec(
    video_id: str,
    title: str,
    subtitle: str = "",
    *,
    night_mode: bool = False,
    explicit_style: str = "",
) -> StylePreset:
    """Select a high-CTR style preset explicitly, by theme, or deterministically."""
    if explicit_style and explicit_style in STYLE_PRESETS:
        return STYLE_PRESETS[explicit_style]
    if night_mode:
        return STYLE_PRESETS["neon_night"]
    combined = f"{title} {subtitle}".lower()
    for preset_name, keywords in _THEME_RULES:
        if any(word in combined for word in keywords):
            return STYLE_PRESETS[preset_name]
    bucket = zlib.crc32(video_id.encode("utf-8"))
    if any(word in combined for word in _LANDMARK_KEYWORDS):
        return STYLE_PRESETS["gold_cinema" if bucket % 2 == 0 else "sunset_amber"]
    return STYLE_PRESETS[_DAY_ROTATION[bucket % len(_DAY_ROTATION)]]


def load_font(candidates: tuple[Path, ...], size: int) -> Any:
    """Load the first existing TrueType font from candidates."""
    for font_path in candidates:
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def fit_headline_font(
    draw: ImageDraw.ImageDraw, text: str, max_width: int, preset: StylePreset
) -> Any:
    """Pick the largest headline font size fitting within max_width."""
    for size in range(112, 52, -4):
        font = load_font(preset.headline_fonts, size)
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=6)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return load_font(preset.headline_fonts, 56)


def draw_headline(
    canvas: Image.Image, text: str, font: Any, x: int, top_y: int, preset: StylePreset
) -> tuple[Image.Image, int]:
    """Render bold stroked headline with Gaussian drop shadow."""
    probe = ImageDraw.Draw(canvas)
    raw = probe.textbbox((0, 0), text, font=font, stroke_width=6)
    draw_y = top_y - raw[1]
    shadow = Image.new("RGBA", THUMB_SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text(
        (x + 5, draw_y + 7),
        text,
        font=font,
        fill=(0, 0, 0, 235),
        stroke_width=8,
        stroke_fill=(0, 0, 0, 235),
    )
    composed = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(radius=9)))
    ImageDraw.Draw(composed).text(
        (x, draw_y),
        text,
        font=font,
        fill=preset.headline_rgb,
        stroke_width=6,
        stroke_fill=(*STROKE_RGB, 255),
    )
    return composed, top_y + (raw[3] - raw[1])


def draw_subtitle_pill(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    top_y: int,
    preset: StylePreset,
    *,
    align: str = "left",
) -> None:
    """Draw a rounded subtitle pill anchored on its left or right edge."""
    font = load_font(preset.subtitle_fonts, 30)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 18, 9
    box_w = tw + 2 * pad_x
    x1 = (x - box_w) if align == "right" else x
    rect = [x1, top_y, x1 + box_w, top_y + th + 2 * pad_y]
    shadow_rect = [rect[0] + 3, rect[1] + 4, rect[2] + 3, rect[3] + 4]
    draw.rounded_rectangle(shadow_rect, radius=10, fill=(0, 0, 0, 155))
    draw.rounded_rectangle(rect, radius=10, fill=(*preset.pill_fill_rgb, 248))
    pos = (x1 + pad_x - bbox[0], top_y + pad_y - bbox[1])
    draw.text(pos, text, font=font, fill=preset.pill_text_rgb)


def draw_badge(
    draw: ImageDraw.ImageDraw, badge: str, preset: StylePreset, *, side: str = "right"
) -> None:
    """Draw top-corner 4K badge on the right or left accented with the preset color."""
    font = load_font(preset.headline_fonts, 32)
    bbox = draw.textbbox((0, 0), badge, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 18, 9
    box_w = tw + 2 * pad_x
    y1 = 32
    if side == "left":
        x1, x2 = 36, 36 + box_w
    else:
        x2 = THUMB_SIZE[0] - 36
        x1 = x2 - box_w
    y2 = y1 + th + 2 * pad_y
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=12,
        fill=(10, 14, 22, 228),
        outline=(*preset.badge_accent_rgb, 255),
        width=3,
    )
    pos = (x1 + pad_x - bbox[0], y1 + pad_y - bbox[1])
    draw.text(pos, badge, font=font, fill=preset.badge_accent_rgb)
