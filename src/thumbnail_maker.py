"""Extract strong 4K/HD video frames and render crisp YouTube thumbnails."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

from src.audio_fetcher import _run_cmd, _yt_dlp_base_cmd, check_ffmpeg_available
from src.exceptions import AudioFetchError, ValidationError
from src.validators import build_watch_url, parse_video_id

logger = logging.getLogger(__name__)

THUMB_SIZE = (1280, 720)
MAX_THUMB_BYTES = 2 * 1024 * 1024
SAMPLE_POSITIONS = (0.22, 0.42, 0.62, 0.78)
FALLBACK_TIMESTAMPS_SEC = (15, 35, 60, 90)
STREAM_TIMEOUT_SEC = 45
FRAME_TIMEOUT_SEC = 35
DEFAULT_THUMBS_DIR = Path(r"C:\Users\holge\OneDrive\Bilder\thumbs")
FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\bahnschrift.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
)
GOLD_RGB = (255, 209, 102)
WHITE_RGB = (255, 255, 255)


@dataclass(frozen=True)
class ThumbnailSpec:
    """Input definition for rendering a video thumbnail."""

    video_id: str
    thumb_title: str
    thumb_subtitle: str = ""
    duration_sec: int | None = None


@dataclass(frozen=True)
class ThumbnailResult:
    """Outcome of generating a single video thumbnail."""

    video_id: str
    output_path: Path | None
    status: str
    error: str = ""


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_path in FONT_CANDIDATES:
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def score_frame(img: Image.Image) -> float:
    """Score frame visual quality by sharpness, saturation, and mid-tone brightness."""
    small = img.convert("RGB").resize((320, 180), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    luma_mean = ImageStat.Stat(gray).mean[0]
    brightness_score = max(0.0, 1.0 - abs(luma_mean - 122.0) / 122.0)
    edge_mean = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
    sat_mean = ImageStat.Stat(small.convert("HSV").getchannel("S")).mean[0]
    sharpness_score = min(edge_mean / 40.0, 1.5)
    saturation_score = min(sat_mean / 110.0, 1.5)
    return (brightness_score * 0.40) + (sharpness_score * 0.35) + (saturation_score * 0.25)


def _sample_timestamps(duration_sec: int | None) -> list[int]:
    if duration_sec is None or duration_sec <= 8:
        return list(FALLBACK_TIMESTAMPS_SEC)
    return [max(2, min(duration_sec - 2, int(duration_sec * f))) for f in SAMPLE_POSITIONS]


def _resolve_stream_url(
    video_id: str,
    *,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> str:
    cmd = [
        *_yt_dlp_base_cmd(cookies_from_browser, cookies_file),
        "-g",
        "-f",
        "bestvideo[height<=1080][ext=mp4]/best[height<=1080]/best",
        "--no-playlist",
        build_watch_url(video_id),
    ]
    out = _run_cmd(cmd, STREAM_TIMEOUT_SEC, f"yt-dlp stream url {video_id}").strip()
    lines = [line.strip() for line in out.splitlines() if line.strip().startswith("http")]
    if not lines:
        raise AudioFetchError(f"No stream URL returned for {video_id}")
    return lines[0]


def _grab_frame_ffmpeg(source: str, sec: int, out_file: Path) -> Image.Image | None:
    ffmpeg_bin = check_ffmpeg_available()
    cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(max(0, sec)), "-i", source,
        "-frames:v", "1", "-q:v", "2", str(out_file),
    ]
    try:
        _run_cmd(cmd, FRAME_TIMEOUT_SEC, f"ffmpeg frame at {sec}s")
    except AudioFetchError:
        return None
    if not out_file.is_file() or out_file.stat().st_size == 0:
        return None
    with Image.open(out_file) as opened:
        return opened.convert("RGB")


def _extract_candidates(source: str, work_dir: Path, timestamps: list[int]) -> list[Image.Image]:
    frames: list[Image.Image] = []
    for idx, sec in enumerate(timestamps):
        frame = _grab_frame_ffmpeg(source, sec, work_dir / f"cand_{idx}.jpg")
        if frame is not None:
            frames.append(frame)
    return frames


def extract_best_frame(
    video_id: str,
    work_dir: Path,
    *,
    duration_sec: int | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> Image.Image:
    """Extract candidate frames from YouTube stream and return the highest-scoring one."""
    vid = parse_video_id(video_id)
    timestamps = _sample_timestamps(duration_sec)
    frames: list[Image.Image] = []
    try:
        stream_url = _resolve_stream_url(
            vid, cookies_from_browser=cookies_from_browser, cookies_file=cookies_file
        )
        frames = _extract_candidates(stream_url, work_dir, timestamps)
    except AudioFetchError as exc:
        logger.warning("Stream seek failed for %s: %s; trying video download", vid, exc)
    if not frames:
        dl_path = work_dir / f"{vid}_fallback.mp4"
        cmd = [
            *_yt_dlp_base_cmd(cookies_from_browser, cookies_file),
            "-f", "bestvideo[height<=720][ext=mp4]/best[height<=720]/best",
            "--max-filesize", "80M", "--no-playlist", "-o", str(dl_path), build_watch_url(vid),
        ]
        _run_cmd(cmd, 120, f"yt-dlp fallback video {vid}")
        frames = _extract_candidates(str(dl_path), work_dir, timestamps)
    if not frames:
        raise AudioFetchError(f"Could not extract any video frames for {vid}")
    return max(frames, key=score_frame)


def _apply_cinematic_grade(img: Image.Image) -> Image.Image:
    fitted = ImageOps.fit(img.convert("RGB"), THUMB_SIZE, method=Image.Resampling.LANCZOS)
    graded = ImageEnhance.Contrast(fitted).enhance(1.12)
    graded = ImageEnhance.Color(graded).enhance(1.18)
    graded = ImageEnhance.Sharpness(graded).enhance(1.15)
    overlay = Image.new("RGBA", THUMB_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    start_y = int(THUMB_SIZE[1] * 0.42)
    span = THUMB_SIZE[1] - start_y
    for y in range(start_y, THUMB_SIZE[1]):
        ratio = (y - start_y) / span
        alpha = int(218 * (ratio ** 1.45))
        draw.line([(0, y), (THUMB_SIZE[0], y)], fill=(8, 12, 18, alpha))
    return Image.alpha_composite(graded.convert("RGBA"), overlay)


def _fit_title_font(draw: ImageDraw.ImageDraw, text: str, max_width: int) -> Any:
    for size in range(96, 48, -4):
        font = _load_font(size)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return _load_font(48)


def _draw_badge(draw: ImageDraw.ImageDraw, badge: str) -> None:
    font = _load_font(34)
    bbox = draw.textbbox((0, 0), badge, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 20, 10
    x2, y1 = THUMB_SIZE[0] - 36, 30
    x1, y2 = x2 - tw - 2 * pad_x, y1 + th + 2 * pad_y
    draw.rounded_rectangle(
        [x1, y1, x2, y2], radius=12, fill=(10, 16, 24, 200), outline=(*GOLD_RGB, 245), width=3
    )
    draw.text((x1 + pad_x, y1 + pad_y - bbox[1]), badge, font=font, fill=WHITE_RGB)


def render_thumbnail(
    frame: Image.Image,
    title: str,
    output_path: Path,
    *,
    subtitle: str = "",
    badge: str = "4K",
) -> Path:
    """Render a styled 1280x720 YouTube thumbnail JPEG under 2 MB."""
    canvas = _apply_cinematic_grade(frame)
    draw = ImageDraw.Draw(canvas)
    clean_title = title.strip().upper()
    clean_sub = subtitle.strip().upper()
    margin_x = 56
    title_font = _fit_title_font(draw, clean_title, THUMB_SIZE[0] - 2 * margin_x)
    t_box = draw.textbbox((0, 0), clean_title, font=title_font)
    title_h = t_box[3] - t_box[1]
    title_y = THUMB_SIZE[1] - 58 - title_h - t_box[1]
    if clean_sub:
        sub_font = _load_font(32)
        s_box = draw.textbbox((0, 0), clean_sub, font=sub_font)
        sub_y = title_y + t_box[1] - (s_box[3] - s_box[1]) - 18 - s_box[1]
        draw.text((margin_x + 2, sub_y + 2), clean_sub, font=sub_font, fill=(0, 0, 0, 210))
        draw.text((margin_x, sub_y), clean_sub, font=sub_font, fill=GOLD_RGB)
    draw.text((margin_x + 4, title_y + 4), clean_title, font=title_font, fill=(0, 0, 0, 220))
    draw.text((margin_x, title_y), clean_title, font=title_font, fill=WHITE_RGB)
    if badge:
        _draw_badge(draw, badge.strip().upper())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rgb = canvas.convert("RGB")
    for quality in (93, 86, 78):
        rgb.save(output_path, format="JPEG", quality=quality, subsampling=0, optimize=True)
        if output_path.stat().st_size <= MAX_THUMB_BYTES:
            return output_path
    return output_path


def load_thumbnail_specs(path: Path) -> list[ThumbnailSpec]:
    """Load thumbnail rendering specs from a UTF-8 JSON list."""
    if not path.is_file():
        raise ValidationError(f"Thumbnail spec file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list):
        raise ValidationError("Thumbnail spec JSON must be a list of objects.")
    specs: list[ThumbnailSpec] = []
    for idx, item in enumerate(data, start=1):
        vid = str(item.get("video_id") or "").strip()
        title = str(item.get("thumb_title") or "").strip()
        if not vid or not title:
            raise ValidationError(f"Spec row {idx} requires non-empty video_id and thumb_title.")
        raw_dur = item.get("duration_sec")
        dur = int(raw_dur) if raw_dur is not None else None
        specs.append(
            ThumbnailSpec(
                video_id=parse_video_id(vid),
                thumb_title=title,
                thumb_subtitle=str(item.get("thumb_subtitle") or "").strip(),
                duration_sec=dur,
            )
        )
    return specs
