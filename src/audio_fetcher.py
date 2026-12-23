"""Audio download, metadata lookup, and ffmpeg clip extraction."""

import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from src.exceptions import AudioFetchError
from src.models import VideoItem
from src.validators import build_watch_url, ensure_safe_path, parse_video_id, validate_browser_name

logger = logging.getLogger(__name__)

YT_DLP_TIMEOUT_SEC = 120
FFMPEG_TIMEOUT_SEC = 45
SAMPLE_DURATION_SEC = 15
MAX_FILESIZE = "50M"
DEFAULT_OFFSETS_FRAC = (0.30, 0.65)
FALLBACK_OFFSETS_SEC = [15, 45]
JS_RUNTIMES = ("deno", "node", "bun")
DOWNLOAD_STRATEGIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("default-audio", ("-f", "bestaudio[filesize<50M]/bestaudio/best", "--retries", "3",
                       "--fragment-retries", "3")),
    ("hls-audio-fallback", ("-f", "bestaudio[protocol^=m3u8]/bestaudio[ext=m4a]/bestaudio/best",
                            "--retries", "3", "--fragment-retries", "3")),
    ("alt-client-fallback", ("--extractor-args", "youtube:player_client=tv,web_safari",
                             "-f", "bestaudio[filesize<50M]/bestaudio/best", "--retries", "2",
                             "--fragment-retries", "2")),
)


def check_ffmpeg_available() -> str:
    """Return ffmpeg executable path or raise AudioFetchError if missing."""
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        raise AudioFetchError("ffmpeg not found on PATH. Install ffmpeg.")
    return ffmpeg_path


def _detect_js_runtime_args() -> list[str]:
    for runtime in JS_RUNTIMES:
        runtime_path = shutil.which(runtime)
        if runtime_path:
            return [
                "--js-runtimes",
                f"{runtime}:{runtime_path}",
                "--remote-components",
                "ejs:github",
            ]
    return []


def _yt_dlp_base_cmd(
    cookies_from_browser: str | None = None, cookies_file: Path | None = None
) -> list[str]:
    browser = cookies_from_browser or os.getenv("YT_COOKIES_FROM_BROWSER") or None
    env_file = os.getenv("YT_COOKIES_FILE") or None
    resolved = cookies_file or (Path(env_file) if not browser and env_file else None)
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", *_detect_js_runtime_args()]
    if browser:
        cmd.extend(["--cookies-from-browser", validate_browser_name(browser)])
    elif resolved is not None:
        if not resolved.is_file():
            raise AudioFetchError(f"Cookies file not found: {resolved}")
        cmd.extend(["--cookies", str(resolved)])
    return cmd


def _run_cmd(cmd: list[str], timeout_sec: int, label: str) -> str:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioFetchError(f"{label} timed out after {timeout_sec}s") from exc
    except OSError as exc:
        raise AudioFetchError(f"{label} failed to start: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise AudioFetchError(f"{label} failed (exit {proc.returncode}): {detail}")
    return proc.stdout


def list_video_ids_from_source(
    source_url: str,
    limit: int | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> list[str]:
    """List validated YouTube video IDs from a playlist or channel URL."""
    cmd = [
        *_yt_dlp_base_cmd(cookies_from_browser, cookies_file),
        "--flat-playlist",
        "--dump-single-json",
    ]
    if limit is not None and limit > 0:
        cmd.extend(["--playlist-end", str(limit)])
    cmd.append(source_url)
    raw = _run_cmd(cmd, YT_DLP_TIMEOUT_SEC, "yt-dlp playlist listing")
    entries = json.loads(raw).get("entries") or []
    return [parse_video_id(str(e["id"])) for e in entries if e.get("id")]


def fetch_video_metadata(
    video_id: str,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> VideoItem:
    """Fetch title, description, and duration for a single YouTube video."""
    watch_url = build_watch_url(video_id)
    cmd = [
        *_yt_dlp_base_cmd(cookies_from_browser, cookies_file),
        "--dump-single-json",
        "--skip-download",
        "--no-playlist",
        watch_url,
    ]
    data = json.loads(_run_cmd(cmd, YT_DLP_TIMEOUT_SEC, f"yt-dlp metadata {video_id}"))
    duration = data.get("duration")
    return VideoItem(
        video_id=video_id,
        title=str(data.get("title") or ""),
        url=watch_url,
        description=str(data.get("description") or ""),
        duration_sec=float(duration) if duration is not None else None,
    )


def download_audio(
    video_id: str,
    work_dir: Path,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> Path:
    """Download bounded audio stream for a video using fallback strategies."""
    watch_url = build_watch_url(video_id)
    base_cmd = _yt_dlp_base_cmd(cookies_from_browser, cookies_file)
    last_error: AudioFetchError | None = None
    for name, extra_args in DOWNLOAD_STRATEGIES:
        for part in work_dir.glob(f"{video_id}.*.part"):
            part.unlink(missing_ok=True)
        cmd = [*base_cmd, *extra_args, "--max-filesize", MAX_FILESIZE, "--no-playlist",
               "-o", str(work_dir / f"{video_id}.%(ext)s"), watch_url]
        try:
            _run_cmd(cmd, YT_DLP_TIMEOUT_SEC, f"yt-dlp download {video_id}")
        except AudioFetchError as exc:
            logger.warning("Download strategy '%s' failed for %s: %s", name, video_id, exc)
            last_error = exc
            continue
        matches = [p for p in work_dir.glob(f"{video_id}.*") if p.is_file() and p.suffix != ".part"]
        if matches:
            return ensure_safe_path(matches[0], work_dir)
        last_error = AudioFetchError(f"No downloaded audio file found for {video_id}")
    raise last_error or AudioFetchError(f"All download strategies failed for {video_id}")


def compute_sample_offsets(
    duration_sec: float | None, sample_sec: int = SAMPLE_DURATION_SEC
) -> list[int]:
    """Compute up to two distinct clip start offsets inside a track duration."""
    if duration_sec is None or duration_sec <= 0:
        return list(FALLBACK_OFFSETS_SEC)
    total = int(duration_sec)
    if total <= sample_sec:
        return [0]
    max_start = total - sample_sec
    offsets: list[int] = []
    for frac in DEFAULT_OFFSETS_FRAC:
        pos = max(0, min(int(total * frac), max_start))
        if pos not in offsets:
            offsets.append(pos)
    return offsets or [0]


def extract_clip(
    audio_path: Path, output_path: Path, start_sec: int, duration_sec: int = SAMPLE_DURATION_SEC
) -> Path:
    """Extract a mono 44.1 kHz MP3 snippet using ffmpeg."""
    ffmpeg_bin = check_ffmpeg_available()
    cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(max(0, start_sec)), "-t", str(max(1, duration_sec)),
        "-i", str(audio_path), "-vn", "-ac", "1", "-ar", "44100", "-b:a", "128k",
        str(output_path),
    ]
    _run_cmd(cmd, FFMPEG_TIMEOUT_SEC, "ffmpeg clip extraction")
    if not output_path.is_file():
        raise AudioFetchError(f"ffmpeg did not create output clip: {output_path}")
    return output_path
