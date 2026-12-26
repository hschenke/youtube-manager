"""Extract strong 4K/HD video frames and delegate high-CTR YouTube thumbnail rendering."""

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from src.audio_fetcher import _run_cmd, _yt_dlp_base_cmd, check_ffmpeg_available
from src.exceptions import AudioFetchError, ValidationError
from src.thumbnail_grade import MAX_THUMB_BYTES, is_night_spec, render_thumbnail, score_frame
from src.thumbnail_styles import THUMB_SIZE, CalloutArrow, compose_collage
from src.validators import build_watch_url, parse_video_id

__all__ = [
    "DEFAULT_THUMBS_DIR",
    "MAX_THUMB_BYTES",
    "THUMB_SIZE",
    "ThumbnailResult",
    "ThumbnailSpec",
    "build_thumb_filename",
    "extract_best_frame",
    "extract_collage_frames",
    "is_night_spec",
    "load_thumbnail_specs",
    "render_thumbnail",
    "score_frame",
]

logger = logging.getLogger(__name__)

SAMPLE_POSITIONS = (0.15, 0.30, 0.45, 0.60, 0.74, 0.86)
NIGHT_SAMPLE_POSITIONS = (0.12, 0.24, 0.36, 0.48, 0.60, 0.72, 0.82, 0.90)
FALLBACK_TIMESTAMPS_SEC = (15, 35, 60, 90)
STREAM_TIMEOUT_SEC = 45
FRAME_TIMEOUT_SEC = 35
DEFAULT_THUMBS_DIR = Path(r"C:\Users\holge\OneDrive\Bilder\thumbs")


@dataclass(frozen=True)
class ThumbnailSpec:
    """Input definition for rendering a video thumbnail."""

    video_id: str
    thumb_title: str
    thumb_subtitle: str = ""
    duration_sec: int | None = None
    night_mode: bool = False
    frame_sec: int | None = None
    color_boost: float = 1.0
    style: str = ""
    collage_secs: tuple[int, ...] = ()
    callout: CalloutArrow | None = None
    text_align: str = "left"


def build_thumb_filename(thumb_title: str, video_id: str) -> str:
    """Build a readable filename combining a short title slug and video ID."""
    slug = re.sub(r"[^a-z0-9]+", "_", thumb_title.lower()).strip("_")[:40].strip("_")
    return f"{slug}_{video_id}.jpg" if slug else f"{video_id}.jpg"


@dataclass(frozen=True)
class ThumbnailResult:
    """Outcome of generating a single video thumbnail."""

    video_id: str
    output_path: Path | None
    status: str
    error: str = ""


def _sample_timestamps(duration_sec: int | None, *, night_mode: bool = False) -> list[int]:
    if duration_sec is None or duration_sec <= 8:
        return list(FALLBACK_TIMESTAMPS_SEC)
    positions = NIGHT_SAMPLE_POSITIONS if night_mode else SAMPLE_POSITIONS
    return [max(2, min(duration_sec - 2, int(duration_sec * f))) for f in positions]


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


def _extract_exact_frame(source: str, work_dir: Path, frame_sec: int) -> Image.Image | None:
    for sec in (max(0, frame_sec), max(0, frame_sec - 2), frame_sec + 2):
        frame = _grab_frame_ffmpeg(source, sec, work_dir / f"exact_{sec}.jpg")
        if frame is not None:
            return frame
    return None


def _download_fallback(
    vid: str, work_dir: Path, cookies_from_browser: str | None, cookies_file: Path | None
) -> Path:
    dl_path = work_dir / f"{vid}_fallback.mp4"
    cmd = [
        *_yt_dlp_base_cmd(cookies_from_browser, cookies_file),
        "-f", "bestvideo[height<=720][ext=mp4]/best[height<=720]/best",
        "--max-filesize", "80M", "--no-playlist", "-o", str(dl_path), build_watch_url(vid),
    ]
    _run_cmd(cmd, 120, f"yt-dlp fallback video {vid}")
    return dl_path


def extract_collage_frames(
    video_id: str,
    work_dir: Path,
    collage_secs: tuple[int, ...],
    *,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> Image.Image:
    """Extract requested timestamps once from stream and compose a panel collage."""
    vid = parse_video_id(video_id)
    source = _resolve_stream_url(
        vid, cookies_from_browser=cookies_from_browser, cookies_file=cookies_file
    )
    frames: list[Image.Image] = []
    for idx, sec in enumerate(collage_secs[:3]):
        frame = _extract_exact_frame(source, work_dir / f"p{idx}", sec)
        if frame is None:
            sub = work_dir / f"p{idx}"
            sub.mkdir(parents=True, exist_ok=True)
            frame = _grab_frame_ffmpeg(source, sec, sub / "raw.jpg")
        if frame is not None:
            frames.append(frame)
    if not frames:
        raise AudioFetchError(f"Could not extract any collage frames for {vid}")
    return compose_collage(frames, THUMB_SIZE)


def extract_best_frame(
    video_id: str,
    work_dir: Path,
    *,
    duration_sec: int | None = None,
    night_mode: bool = False,
    frame_sec: int | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> Image.Image:
    """Extract candidate frames from YouTube stream and return the highest-scoring one."""
    vid = parse_video_id(video_id)
    timestamps = _sample_timestamps(duration_sec, night_mode=night_mode)
    frames: list[Image.Image] = []
    try:
        stream_url = _resolve_stream_url(
            vid, cookies_from_browser=cookies_from_browser, cookies_file=cookies_file
        )
        if frame_sec is not None:
            exact = _extract_exact_frame(stream_url, work_dir, frame_sec)
            if exact is not None:
                return exact
        frames = _extract_candidates(stream_url, work_dir, timestamps)
    except AudioFetchError as exc:
        logger.warning("Stream seek failed for %s: %s; trying video download", vid, exc)
    if not frames:
        dl_path = _download_fallback(vid, work_dir, cookies_from_browser, cookies_file)
        if frame_sec is not None:
            exact = _extract_exact_frame(str(dl_path), work_dir, frame_sec)
            if exact is not None:
                return exact
        frames = _extract_candidates(str(dl_path), work_dir, timestamps)
    if not frames:
        raise AudioFetchError(f"Could not extract any video frames for {vid}")
    return max(frames, key=lambda frame: score_frame(frame, night_mode=night_mode))


def _parse_callout(raw: object, row_idx: int) -> CalloutArrow | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or "start" not in raw or "end" not in raw:
        raise ValidationError(f"Spec row {row_idx} callout requires start and end [x, y].")
    start = (int(raw["start"][0]), int(raw["start"][1]))
    end = (int(raw["end"][0]), int(raw["end"][1]))
    color_raw = raw.get("color_rgb")
    if isinstance(color_raw, list) and len(color_raw) == 3:
        color = (int(color_raw[0]), int(color_raw[1]), int(color_raw[2]))
    else:
        color = (255, 215, 30)
    return CalloutArrow(start=start, end=end, label=str(raw.get("label") or ""), color_rgb=color)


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
        subtitle = str(item.get("thumb_subtitle") or "").strip()
        raw_dur, raw_night = item.get("duration_sec"), item.get("night_mode")
        raw_sec, raw_boost = item.get("frame_sec"), item.get("color_boost")
        raw_collage = item.get("collage_secs") or []
        raw_align = str(item.get("text_align") or "").strip().lower()
        if raw_align not in ("", "left", "right"):
            raise ValidationError(
                f"Spec row {idx} text_align must be 'left' or 'right', got '{raw_align}'."
            )
        night = bool(raw_night) if raw_night is not None else is_night_spec(title, subtitle)
        specs.append(
            ThumbnailSpec(
                video_id=parse_video_id(vid),
                thumb_title=title,
                thumb_subtitle=subtitle,
                duration_sec=int(raw_dur) if raw_dur is not None else None,
                night_mode=night,
                frame_sec=int(raw_sec) if raw_sec is not None else None,
                color_boost=float(raw_boost) if raw_boost is not None else 1.0,
                style=str(item.get("style") or "").strip(),
                collage_secs=tuple(int(sec) for sec in raw_collage),
                callout=_parse_callout(item.get("callout"), idx),
                text_align=raw_align or "left",
            )
        )
    return specs
