"""Strict input, YouTube identifier, and path traversal validators."""

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.exceptions import ValidationError

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
CHANNEL_HANDLE_RE = re.compile(r"^@[A-Za-z0-9._-]{3,50}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
ALLOWED_BROWSERS = frozenset({"chrome", "edge", "firefox", "brave", "opera", "vivaldi"})

YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "www.youtu.be",
        "studio.youtube.com",
    }
)


def _validate_youtube_url(raw: str) -> tuple[str, list[str], dict[str, list[str]]]:
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in YOUTUBE_HOSTS:
        raise ValidationError(f"Unsupported URL host: {raw}")
    parts = [p for p in parsed.path.split("/") if p]
    return parsed.netloc.lower(), parts, parse_qs(parsed.query)


def parse_video_id(raw: str) -> str:
    """Extract and validate an 11-character YouTube video ID."""
    value = raw.strip()
    if VIDEO_ID_RE.fullmatch(value):
        return value
    host, parts, query = _validate_youtube_url(value)
    candidate = ""
    if host in {"youtu.be", "www.youtu.be"} and parts:
        candidate = parts[0]
    elif "v" in query and query["v"]:
        candidate = query["v"][0]
    elif len(parts) >= 2 and parts[0] in {"shorts", "video", "embed", "live"}:
        candidate = parts[1]
    if not VIDEO_ID_RE.fullmatch(candidate):
        raise ValidationError(f"Invalid YouTube video ID or URL: {raw}")
    return candidate


def parse_playlist_id(raw: str) -> str:
    """Extract and validate a YouTube playlist ID."""
    value = raw.strip()
    if PLAYLIST_ID_RE.fullmatch(value):
        return value
    _, _, query = _validate_youtube_url(value)
    candidate = query.get("list", [""])[0]
    if not PLAYLIST_ID_RE.fullmatch(candidate):
        raise ValidationError(f"Invalid YouTube playlist ID or URL: {raw}")
    return candidate


def parse_channel_url(raw: str) -> str:
    """Normalize a YouTube @handle or channel URL to its videos tab URL."""
    value = raw.strip()
    if CHANNEL_HANDLE_RE.fullmatch(value):
        return f"https://www.youtube.com/{value}/videos"
    _, parts, _ = _validate_youtube_url(value)
    if parts and CHANNEL_HANDLE_RE.fullmatch(parts[0]):
        return f"https://www.youtube.com/{parts[0]}/videos"
    raise ValidationError(f"Invalid YouTube channel handle or URL: {raw}")


def build_watch_url(video_id: str) -> str:
    """Build a canonical YouTube watch URL from a validated video ID."""
    clean_id = parse_video_id(video_id)
    return f"https://www.youtube.com/watch?v={clean_id}"


def parse_channel_id(raw: str) -> str:
    """Validate a canonical 24-character YouTube channel ID (UC...)."""
    value = raw.strip()
    if not CHANNEL_ID_RE.fullmatch(value):
        raise ValidationError(f"Invalid YouTube channel ID: {raw}")
    return value


def build_channel_shorts_url(channel_id: str) -> str:
    """Build the official YouTube Shorts tab URL for a channel ID."""
    return f"https://www.youtube.com/channel/{parse_channel_id(channel_id)}/shorts"


def ensure_safe_path(path: Path, base_dir: Path) -> Path:
    """Ensure resolved path stays inside resolved base_dir."""
    resolved_base = base_dir.resolve()
    resolved_target = path.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise ValidationError(f"Path escapes base directory: {path}")
    return resolved_target


def validate_browser_name(raw: str) -> str:
    """Validate browser name for yt-dlp --cookies-from-browser."""
    browser = raw.strip().lower()
    if browser not in ALLOWED_BROWSERS:
        allowed = ", ".join(sorted(ALLOWED_BROWSERS))
        raise ValidationError(f"Unsupported browser '{raw}'. Allowed: {allowed}")
    return browser
