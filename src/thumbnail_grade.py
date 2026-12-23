"""Pure Pillow frame scoring, color grading, and high-CTR thumbnail rendering."""

import math
from pathlib import Path
from typing import Any

from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFile,
    ImageFilter,
    ImageFont,
    ImageOps,
    ImageStat,
)

ImageFile.MAXBLOCK = 4 * 1024 * 1024

THUMB_SIZE = (1280, 720)
MAX_THUMB_BYTES = 2 * 1024 * 1024
HEADLINE_FONTS = (
    Path(r"C:\Windows\Fonts\ariblk.ttf"),
    Path(r"C:\Windows\Fonts\impact.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
)
SUBTITLE_FONTS = (
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\ariblk.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
)
NIGHT_KEYWORDS = (
    "night",
    "firework",
    "midnight",
    "neon",
    "new year",
    "silvester",
    "after dark",
    "nightlife",
)
GOLD_FILL_RGB = (255, 200, 15)
DARK_TEXT_RGB = (12, 16, 24)
WHITE_RGB = (255, 255, 255)
STROKE_RGB = (8, 12, 20)
HEADLINE_X = 48
HEADLINE_TOP_Y = 32
BADGE_RESERVE_PX = 205
SCRIM_HEIGHT_RATIO = 0.44


def is_night_spec(title: str, subtitle: str = "") -> bool:
    """Detect whether a thumbnail spec refers to a night or fireworks video."""
    combined = f"{title} {subtitle}".lower()
    return any(keyword in combined for keyword in NIGHT_KEYWORDS)


def _score_day_frame(small: Image.Image, gray: Image.Image) -> float:
    luma_stat = ImageStat.Stat(gray)
    brightness = max(0.0, 1.0 - abs(luma_stat.mean[0] - 126.0) / 126.0)
    contrast = min(luma_stat.stddev[0] / 65.0, 1.1)
    edge_mean = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
    sat_mean = ImageStat.Stat(small.convert("HSV").getchannel("S")).mean[0]
    sharpness = min(edge_mean / 42.0, 1.4)
    saturation = min(sat_mean / 100.0, 1.5)
    score = (brightness * 0.30) + (saturation * 0.38) + (sharpness * 0.22) + (contrast * 0.10)
    hist = gray.histogram()
    total = float(sum(hist)) or 1.0
    if (sum(hist[245:]) / total) > 0.06:
        score *= 0.70
    return score


def _score_night_frame(small: Image.Image, gray: Image.Image) -> float:
    hist = gray.histogram()
    total = float(sum(hist)) or 1.0
    luma_mean = ImageStat.Stat(gray).mean[0]
    dark_ratio = sum(hist[:70]) / total
    highlight_ratio = sum(hist[175:]) / total
    bright_ratio = sum(hist[120:]) / total
    if luma_mean < 6.0 or highlight_ratio < 0.002:
        return 0.02
    dark_score = min(dark_ratio / 0.75, 1.0)
    light_pop = min(highlight_ratio / 0.06, 1.2)
    sharpness = min(ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0] / 35.0, 1.5)
    saturation = min(ImageStat.Stat(small.convert("HSV").getchannel("S")).mean[0] / 110.0, 1.5)
    score = (dark_score * 0.38) + (light_pop * 0.27) + (sharpness * 0.20) + (saturation * 0.15)
    if luma_mean > 105.0 or bright_ratio > 0.50:
        score *= 0.12
    return score


def score_frame(img: Image.Image, *, night_mode: bool = False) -> float:
    """Score frame quality for daytime or night-scene YouTube thumbnails."""
    small = img.convert("RGB").resize((320, 180), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    if night_mode:
        return _score_night_frame(small, gray)
    return _score_day_frame(small, gray)


def _build_scurve_lut(*, night_mode: bool) -> list[int]:
    strength = 0.34 if night_mode else 0.22
    r_lut: list[int] = []
    g_lut: list[int] = []
    b_lut: list[int] = []
    for i in range(256):
        x = i / 255.0
        base = (x - strength * math.sin(2.0 * math.pi * x) / (2.0 * math.pi)) * 255.0
        r_shift = 0.0 if night_mode else 3.5 * math.exp(-(((x - 0.75) / 0.22) ** 2))
        b_shift = 0.0 if night_mode else 3.0 * math.exp(-(((x - 0.35) / 0.22) ** 2))
        r_lut.append(max(0, min(255, round(base + r_shift))))
        g_lut.append(max(0, min(255, round(base))))
        b_lut.append(max(0, min(255, round(base + b_shift))))
    return r_lut + g_lut + b_lut


def _boost_vibrance(img: Image.Image, gamma: float) -> Image.Image:
    h_ch, s_ch, v_ch = img.convert("HSV").split()
    sat_lut = [min(255, round(255.0 * ((i / 255.0) ** gamma))) for i in range(256)]
    return Image.merge("HSV", (h_ch, s_ch.point(sat_lut), v_ch)).convert("RGB")


def _add_top_scrim(img: Image.Image, *, night_mode: bool) -> Image.Image:
    overlay = Image.new("RGBA", THUMB_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    scrim_h = int(THUMB_SIZE[1] * SCRIM_HEIGHT_RATIO)
    max_alpha = 165 if night_mode else 200
    for y in range(scrim_h):
        alpha = int(max_alpha * ((1.0 - (y / scrim_h)) ** 1.65))
        draw.line([(0, y), (THUMB_SIZE[0], y)], fill=(6, 10, 18, alpha))
    return Image.alpha_composite(img.convert("RGBA"), overlay)


def apply_pop_grade(
    img: Image.Image, *, night_mode: bool = False, color_boost: float = 1.0
) -> Image.Image:
    """Apply autocontrast, S-curve, HSV vibrance, clarity, and top gradient scrim."""
    fitted = ImageOps.fit(img.convert("RGB"), THUMB_SIZE, method=Image.Resampling.LANCZOS)
    cutoff: tuple[float, float] = (0.2, 1.0) if night_mode else (0.1, 0.1)
    graded = ImageOps.autocontrast(fitted, cutoff=cutoff)
    graded = graded.point(_build_scurve_lut(night_mode=night_mode))
    graded = _boost_vibrance(graded, gamma=0.66 if night_mode else 0.78)
    if color_boost != 1.0:
        graded = ImageEnhance.Color(graded).enhance(color_boost)
    unsharp = (2.0, 145, 4) if night_mode else (1.4, 95, 5)
    graded = graded.filter(ImageFilter.UnsharpMask(*unsharp))
    return _add_top_scrim(graded, night_mode=night_mode)


def _load_font(
    candidates: tuple[Path, ...], size: int
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_path in candidates:
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def _fit_headline_font(draw: ImageDraw.ImageDraw, text: str, max_width: int) -> Any:
    for size in range(108, 52, -4):
        font = _load_font(HEADLINE_FONTS, size)
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=6)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return _load_font(HEADLINE_FONTS, 56)


def _draw_headline(
    canvas: Image.Image, text: str, font: Any, x: int, top_y: int
) -> tuple[Image.Image, int]:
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
        fill=WHITE_RGB,
        stroke_width=6,
        stroke_fill=(*STROKE_RGB, 255),
    )
    return composed, top_y + (raw[3] - raw[1])


def _draw_subtitle_pill(draw: ImageDraw.ImageDraw, text: str, x: int, top_y: int) -> None:
    font = _load_font(SUBTITLE_FONTS, 30)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 18, 9
    rect = [x, top_y, x + tw + 2 * pad_x, top_y + th + 2 * pad_y]
    draw.rounded_rectangle(
        [rect[0] + 3, rect[1] + 4, rect[2] + 3, rect[3] + 4], radius=10, fill=(0, 0, 0, 150)
    )
    draw.rounded_rectangle(rect, radius=10, fill=(*GOLD_FILL_RGB, 248))
    draw.text((x + pad_x - bbox[0], top_y + pad_y - bbox[1]), text, font=font, fill=DARK_TEXT_RGB)


def _draw_badge(draw: ImageDraw.ImageDraw, badge: str) -> None:
    font = _load_font(HEADLINE_FONTS, 32)
    bbox = draw.textbbox((0, 0), badge, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 18, 9
    x2, y1 = THUMB_SIZE[0] - 36, 32
    x1, y2 = x2 - tw - 2 * pad_x, y1 + th + 2 * pad_y
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=12,
        fill=(10, 14, 22, 225),
        outline=(*GOLD_FILL_RGB, 255),
        width=3,
    )
    draw.text(
        (x1 + pad_x - bbox[0], y1 + pad_y - bbox[1]), badge, font=font, fill=GOLD_FILL_RGB
    )


def _save_jpeg_under_limit(rgb: Image.Image, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    for quality in (93, 86, 78):
        try:
            rgb.save(output_path, format="JPEG", quality=quality, subsampling=0, optimize=True)
        except OSError:
            rgb.save(output_path, format="JPEG", quality=quality, subsampling=0, optimize=False)
        if output_path.stat().st_size <= MAX_THUMB_BYTES:
            return output_path
    return output_path


def render_thumbnail(
    frame: Image.Image,
    title: str,
    output_path: Path,
    *,
    subtitle: str = "",
    badge: str = "4K",
    night_mode: bool = False,
    color_boost: float = 1.0,
) -> Path:
    """Render a high-CTR 1280x720 YouTube thumbnail JPEG under 2 MB."""
    canvas = apply_pop_grade(frame, night_mode=night_mode, color_boost=color_boost)
    clean_title = title.strip().upper()
    clean_sub = subtitle.strip().upper()
    max_width = THUMB_SIZE[0] - HEADLINE_X - BADGE_RESERVE_PX
    title_font = _fit_headline_font(ImageDraw.Draw(canvas), clean_title, max_width)
    canvas, headline_bottom = _draw_headline(
        canvas, clean_title, title_font, HEADLINE_X, HEADLINE_TOP_Y
    )
    draw = ImageDraw.Draw(canvas)
    if clean_sub:
        _draw_subtitle_pill(draw, clean_sub, HEADLINE_X, headline_bottom + 14)
    if badge:
        _draw_badge(draw, badge.strip().upper())
    return _save_jpeg_under_limit(canvas.convert("RGB"), output_path)
