"""Channel inventory parsing, filtering, and UTF-8 export helpers."""

import csv
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.backup import save_json_utf8
from src.exceptions import ValidationError
from src.models import ChannelInfo, ChannelVideo

SHORT_MAX_DURATION_SEC = 60
ALLOWED_PRIVACY_FILTERS = frozenset({"all", "public", "unlisted", "private"})
ISO8601_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)
INVENTORY_CSV_COLUMNS = (
    "video_id",
    "url",
    "title",
    "privacy_status",
    "published_at",
    "duration_sec",
    "is_short_candidate",
    "view_count",
    "like_count",
    "comment_count",
    "category_id",
    "tags",
    "description",
)


def parse_iso8601_duration(raw: str | None) -> int | None:
    """Parse YouTube ISO 8601 duration string into integer seconds."""
    if not raw:
        return None
    match = ISO8601_DURATION_RE.fullmatch(raw.strip())
    if not match or not any(match.groupdict().values()):
        return None
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _safe_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse_channel_video(item: dict[str, Any]) -> ChannelVideo:
    """Convert a YouTube Data API videos.list item into a ChannelVideo model."""
    snippet = item.get("snippet") or {}
    details = item.get("contentDetails") or {}
    status = item.get("status") or {}
    stats = item.get("statistics") or {}
    duration_sec = parse_iso8601_duration(details.get("duration"))
    tags = tuple(str(tag) for tag in (snippet.get("tags") or ()))
    is_short = duration_sec is not None and duration_sec <= SHORT_MAX_DURATION_SEC
    return ChannelVideo(
        video_id=str(item.get("id") or ""),
        title=str(snippet.get("title") or ""),
        description=str(snippet.get("description") or ""),
        published_at=str(snippet.get("publishedAt") or ""),
        privacy_status=str(status.get("privacyStatus") or "unknown"),
        category_id=str(snippet.get("categoryId") or ""),
        tags=tags,
        duration_sec=duration_sec,
        view_count=_safe_int(stats.get("viewCount")),
        like_count=_safe_int(stats.get("likeCount")),
        comment_count=_safe_int(stats.get("commentCount")),
        default_language=snippet.get("defaultLanguage"),
        default_audio_language=snippet.get("defaultAudioLanguage"),
        is_short_candidate=is_short,
    )


def filter_videos(
    videos: list[ChannelVideo],
    *,
    privacy: str = "all",
    shorts_only: bool = False,
    max_views: int | None = None,
) -> list[ChannelVideo]:
    """Filter channel videos by privacy status, short candidate flag, and max views."""
    normalized_privacy = privacy.strip().lower()
    if normalized_privacy not in ALLOWED_PRIVACY_FILTERS:
        allowed = ", ".join(sorted(ALLOWED_PRIVACY_FILTERS))
        raise ValidationError(f"Invalid privacy filter '{privacy}'. Allowed: {allowed}")
    result: list[ChannelVideo] = []
    for video in videos:
        if normalized_privacy != "all" and video.privacy_status != normalized_privacy:
            continue
        if shorts_only and not video.is_short_candidate:
            continue
        if max_views is not None and video.view_count > max_views:
            continue
        result.append(video)
    return result


def channel_video_to_dict(video: ChannelVideo) -> dict[str, Any]:
    """Serialize a ChannelVideo instance to a plain JSON-friendly dictionary."""
    data = asdict(video)
    data["tags"] = list(video.tags)
    data["url"] = video.url
    return data


def write_inventory_json(
    output_path: Path, channel: ChannelInfo, videos: list[ChannelVideo]
) -> Path:
    """Export channel info and videos to UTF-8 JSON without BOM."""
    payload: dict[str, Any] = {
        "exported_at_utc": datetime.now(UTC).isoformat(),
        "channel": asdict(channel),
        "count": len(videos),
        "videos": [channel_video_to_dict(video) for video in videos],
    }
    return save_json_utf8(output_path, payload)


def write_inventory_csv(output_path: Path, videos: list[ChannelVideo]) -> Path:
    """Export channel videos to UTF-8 CSV without BOM."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INVENTORY_CSV_COLUMNS)
        writer.writeheader()
        for video in videos:
            writer.writerow(
                {
                    "video_id": video.video_id,
                    "url": video.url,
                    "title": video.title,
                    "privacy_status": video.privacy_status,
                    "published_at": video.published_at,
                    "duration_sec": "" if video.duration_sec is None else video.duration_sec,
                    "is_short_candidate": "yes" if video.is_short_candidate else "no",
                    "view_count": video.view_count,
                    "like_count": video.like_count,
                    "comment_count": video.comment_count,
                    "category_id": video.category_id,
                    "tags": " | ".join(video.tags),
                    "description": video.description,
                }
            )
    return output_path.resolve()


def load_inventory_json(input_path: Path) -> list[ChannelVideo]:
    """Load ChannelVideo entries from a previously exported inventory JSON file."""
    if not input_path.is_file():
        raise ValidationError(f"Inventory JSON file not found: {input_path}")
    try:
        payload = json.loads(input_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Could not read inventory JSON {input_path}: {exc}") from exc
    raw_videos = payload.get("videos")
    if not isinstance(raw_videos, list):
        raise ValidationError(f"Inventory JSON missing 'videos' list: {input_path}")
    return [
        ChannelVideo(
            video_id=str(item.get("video_id") or ""),
            title=str(item.get("title") or ""),
            description=str(item.get("description") or ""),
            published_at=str(item.get("published_at") or ""),
            privacy_status=str(item.get("privacy_status") or "unknown"),
            category_id=str(item.get("category_id") or ""),
            tags=tuple(str(tag) for tag in (item.get("tags") or ())),
            duration_sec=item.get("duration_sec"),
            view_count=_safe_int(item.get("view_count")),
            like_count=_safe_int(item.get("like_count")),
            comment_count=_safe_int(item.get("comment_count")),
            default_language=item.get("default_language"),
            default_audio_language=item.get("default_audio_language"),
            is_short_candidate=bool(item.get("is_short_candidate", False)),
        )
        for item in raw_videos
    ]


def load_inventory_channel_id(input_path: Path) -> str | None:
    """Return channel_id stored in an exported inventory JSON file, if present."""
    if not input_path.is_file():
        return None
    try:
        payload = json.loads(input_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    channel = payload.get("channel")
    if isinstance(channel, dict) and channel.get("channel_id"):
        return str(channel["channel_id"])
    return None
