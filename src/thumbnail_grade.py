"""Pure Pillow frame scoring, color grading, and high-CTR thumbnail rendering."""

import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFile, ImageFilter, ImageOps, ImageStat

from src.thumbnail_styles import (
    THUMB_SIZE,
    CalloutArrow,
    draw_badge,
    draw_callout_arrow,
    draw_headline,
    draw_subtitle_pill,
    fit_headline_font,
    pick_style_for_spec,
)

ImageFile.MAXBLOCK = 4 * 1024 * 1024

MAX_THUMB_BYTES = 2 * 1024 * 1024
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
    strength = 0.34 if night_mode else 0.26
    r_lut: list[int] = []
    g_lut: list[int] = []
    b_lut: list[int] = []
    for i in range(256):
        x = i / 255.0
        base = (x - strength * math.sin(2.0 * math.pi * x) / (2.0 * math.pi)) * 255.0
        r_shift = 0.0 if night_mode else 4.2 * math.exp(-(((x - 0.75) / 0.22) ** 2))
        b_shift = 0.0 if night_mode else 3.8 * math.exp(-(((x - 0.35) / 0.22) ** 2))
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
    """Apply autocontrast, S-curve, HSV vibrance, color pop, clarity, and top scrim."""
    fitted = ImageOps.fit(img.convert("RGB"), THUMB_SIZE, method=Image.Resampling.LANCZOS)
    cutoff: tuple[float, float] = (0.2, 1.0) if night_mode else (0.15, 0.12)
    graded = ImageOps.autocontrast(fitted, cutoff=cutoff)
    graded = graded.point(_build_scurve_lut(night_mode=night_mode))
    graded = _boost_vibrance(graded, gamma=0.62 if night_mode else 0.70)
    color_factor = (1.10 if night_mode else 1.12) * color_boost
    graded = ImageEnhance.Color(graded).enhance(color_factor)
    graded = ImageEnhance.Contrast(graded).enhance(1.06)
    unsharp = (2.0, 145, 4) if night_mode else (1.5, 105, 4)
    graded = graded.filter(ImageFilter.UnsharpMask(*unsharp))
    return _add_top_scrim(graded, night_mode=night_mode)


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
    style: str = "",
    video_id: str = "",
    callout: CalloutArrow | None = None,
    text_align: str = "left",
) -> Path:
    """Render a high-CTR 1280x720 YouTube thumbnail JPEG under 2 MB."""
    preset = pick_style_for_spec(
        video_id, title, subtitle, night_mode=night_mode, explicit_style=style
    )
    canvas = apply_pop_grade(frame, night_mode=night_mode, color_boost=color_boost)
    if callout is not None:
        canvas = draw_callout_arrow(canvas, callout)
    clean_title = title.strip().upper()
    clean_sub = subtitle.strip().upper()
    clean_badge = badge.strip().upper()
    if clean_badge == "4K" and re.search(r"\b4K\b", f"{clean_title} {clean_sub}"):
        clean_badge = ""
    align = "right" if text_align.strip().lower() == "right" else "left"
    max_width = THUMB_SIZE[0] - HEADLINE_X - (BADGE_RESERVE_PX if clean_badge else HEADLINE_X)
    probe = ImageDraw.Draw(canvas)
    title_font = fit_headline_font(probe, clean_title, max_width, preset)
    if align == "right":
        bbox = probe.textbbox((0, 0), clean_title, font=title_font, stroke_width=6)
        anchor_x = THUMB_SIZE[0] - HEADLINE_X
        headline_x = anchor_x - (bbox[2] - bbox[0])
        badge_side = "left"
    else:
        anchor_x = HEADLINE_X
        headline_x = HEADLINE_X
        badge_side = "right"
    canvas, headline_bottom = draw_headline(
        canvas, clean_title, title_font, headline_x, HEADLINE_TOP_Y, preset
    )
    draw = ImageDraw.Draw(canvas)
    if clean_sub:
        draw_subtitle_pill(draw, clean_sub, anchor_x, headline_bottom + 14, preset, align=align)
    if clean_badge:
        draw_badge(draw, clean_badge, preset, side=badge_side)
    return _save_jpeg_under_limit(canvas.convert("RGB"), output_path)
