"""Callout arrow overlay and multi-panel collage composition for thumbnails."""

import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

THUMB_SIZE = (1280, 720)
STROKE_RGB = (8, 12, 20)
FONTS_DIR = Path(r"C:\Windows\Fonts")
DIVIDER_PX = 8
DARK_EDGE_PX = 2


@dataclass(frozen=True)
class CalloutArrow:
    """Arrow overlay highlighting a subject inside a 1280x720 thumbnail."""

    start: tuple[int, int]
    end: tuple[int, int]
    label: str = ""
    color_rgb: tuple[int, int, int] = (255, 215, 30)


def _arrow_points(callout: CalloutArrow) -> tuple[tuple[int, int], list[tuple[float, float]]]:
    dx, dy = callout.end[0] - callout.start[0], callout.end[1] - callout.start[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    head_len, head_half = 42.0, 24.0
    base_x, base_y = callout.end[0] - ux * head_len, callout.end[1] - uy * head_len
    shaft_end = (round(base_x + ux * 6), round(base_y + uy * 6))
    triangle = [
        (float(callout.end[0]), float(callout.end[1])),
        (base_x + px * head_half, base_y + py * head_half),
        (base_x - px * head_half, base_y - py * head_half),
    ]
    return shaft_end, triangle


def _draw_callout_label(
    draw: ImageDraw.ImageDraw, callout: CalloutArrow, canvas_size: tuple[int, int]
) -> None:
    font_path = FONTS_DIR / "ariblk.ttf"
    if not font_path.is_file():
        font_path = FONTS_DIR / "arialbd.ttf"
    font = (
        ImageFont.truetype(str(font_path), size=24)
        if font_path.is_file()
        else ImageFont.load_default()
    )
    text = callout.label.strip().upper()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    lx = max(20, min(canvas_size[0] - tw - 44, callout.start[0] - tw // 2 - 12))
    ly = max(20, min(canvas_size[1] - th - 36, callout.start[1] - th - 26))
    draw.rounded_rectangle(
        [lx, ly, lx + tw + 24, ly + th + 14],
        radius=8,
        fill=(*callout.color_rgb, 250),
        outline=(*STROKE_RGB, 255),
        width=3,
    )
    draw.text((lx + 12 - bbox[0], ly + 7 - bbox[1]), text, font=font, fill=(12, 16, 24))


def draw_callout_arrow(canvas: Image.Image, callout: CalloutArrow) -> Image.Image:
    """Draw a shadowed high-contrast arrow and optional label pill on canvas."""
    shaft_end, tri = _arrow_points(callout)
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    s_start = (callout.start[0] + 4, callout.start[1] + 5)
    s_end = (shaft_end[0] + 4, shaft_end[1] + 5)
    sd.line([s_start, s_end], fill=(0, 0, 0, 210), width=16)
    sd.polygon([(x + 4, y + 5) for x, y in tri], fill=(0, 0, 0, 210))
    blurred = shadow.filter(ImageFilter.GaussianBlur(radius=6))
    composed = Image.alpha_composite(canvas.convert("RGBA"), blurred)
    draw = ImageDraw.Draw(composed)
    draw.line([callout.start, shaft_end], fill=(*STROKE_RGB, 255), width=18)
    draw.line([callout.start, shaft_end], fill=(*callout.color_rgb, 255), width=11)
    draw.polygon(tri, fill=(*callout.color_rgb, 255), outline=(*STROKE_RGB, 255))
    if callout.label.strip():
        _draw_callout_label(draw, callout, canvas.size)
    return composed


def compose_collage(frames: list[Image.Image], size: tuple[int, int] = THUMB_SIZE) -> Image.Image:
    """Compose 2 or 3 frames into equal vertical panels with crisp dividers."""
    if not frames:
        raise ValueError("compose_collage requires at least one frame")
    if len(frames) == 1:
        return ImageOps.fit(frames[0].convert("RGB"), size, method=Image.Resampling.LANCZOS)
    selected = frames[:3]
    count = len(selected)
    total_w, total_h = size
    panel_w = (total_w - DIVIDER_PX * (count - 1)) // count
    canvas = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    x = 0
    for idx, frame in enumerate(selected):
        w = (total_w - x) if idx == count - 1 else panel_w
        panel = ImageOps.fit(frame.convert("RGB"), (w, total_h), method=Image.Resampling.LANCZOS)
        canvas.paste(panel, (x, 0))
        if idx < count - 1:
            dx = x + w
            draw.rectangle([dx - DARK_EDGE_PX, 0, dx - 1, total_h], fill=(12, 16, 24))
            draw.rectangle([dx, 0, dx + DIVIDER_PX - 1, total_h], fill=(255, 255, 255))
            right_edge = dx + DIVIDER_PX + DARK_EDGE_PX - 1
            draw.rectangle([dx + DIVIDER_PX, 0, right_edge, total_h], fill=(12, 16, 24))
        x += w + DIVIDER_PX
    return canvas
