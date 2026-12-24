"""Safe playlist membership insertion helpers with deduplication and quota logging."""

import json
import logging
from pathlib import Path
from typing import Any

from googleapiclient.errors import HttpError

from src.backup import estimate_quota
from src.exceptions import ValidationError, YouTubeApiError
from src.models import ApplySummary
from src.validators import parse_playlist_id, parse_video_id
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def _extract_video_id(entry: Any, index: int) -> str:
    if isinstance(entry, str):
        return parse_video_id(entry)
    if isinstance(entry, dict) and entry.get("video_id"):
        return parse_video_id(str(entry["video_id"]))
    raise ValidationError(
        f"Playlist input entry {index} must be a video ID string or object with 'video_id'."
    )


def _dedupe_video_ids(raw_ids: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for raw in raw_ids:
        vid = parse_video_id(raw)
        if vid not in seen:
            seen.add(vid)
            unique.append(vid)
    return unique


def load_playlist_video_ids_input(path: Path) -> tuple[str | None, list[str]]:
    """Load optional playlist_id and deduplicated video IDs from a UTF-8 JSON file."""
    if not path.is_file():
        raise ValidationError(f"Playlist input JSON not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Could not read playlist input JSON '{path}': {exc}") from exc
    playlist_id: str | None = None
    if isinstance(payload, dict):
        if payload.get("playlist_id"):
            playlist_id = parse_playlist_id(str(payload["playlist_id"]))
        raw_list = payload.get("video_ids")
        if raw_list is None:
            raw_list = payload.get("items")
    elif isinstance(payload, list):
        raw_list = payload
    else:
        raise ValidationError("Playlist input JSON must be a list or an object with 'video_ids'.")
    if not isinstance(raw_list, list):
        raise ValidationError("Playlist input 'video_ids'/'items' must be a list.")
    extracted = [_extract_video_id(entry, idx) for idx, entry in enumerate(raw_list)]
    return playlist_id, _dedupe_video_ids(extracted)


def insert_playlist_item(service: Any, playlist_id: str, video_id: str) -> None:
    """Insert a single video into a YouTube playlist via playlistItems.insert."""
    pid = parse_playlist_id(playlist_id)
    vid = parse_video_id(video_id)
    body = {
        "snippet": {
            "playlistId": pid,
            "resourceId": {"kind": "youtube#video", "videoId": vid},
        }
    }
    try:
        service.playlistItems().insert(part="snippet", body=body).execute()
    except HttpError as exc:
        raise YouTubeApiError(
            f"YouTube API playlist insert failed for {vid} -> {pid}: {exc}"
        ) from exc
    logger.info("Added video %s to playlist %s", vid, pid)


def _log_playlist_quota(pending_count: int) -> None:
    quota = estimate_quota("playlistItems.insert", pending_count)
    logger.info(
        "Estimated write quota: %d units for %d playlist inserts (daily limit %d)",
        quota.total_units,
        quota.item_count,
        quota.daily_limit,
    )
    if not quota.fits_daily_quota:
        logger.warning("Estimated quota exceeds daily limit; consider --limit to batch inserts.")


def add_videos_to_playlist(
    yt_client: YouTubeClient,
    playlist_id: str,
    video_ids: list[str],
    *,
    execute: bool = False,
    limit: int | None = None,
) -> ApplySummary:
    """Deduplicate against existing playlist items and preview or insert missing videos."""
    pid = parse_playlist_id(playlist_id)
    unique_ids = _dedupe_video_ids(video_ids)
    existing = set(yt_client.list_playlist_video_ids(pid))
    pending = [vid for vid in unique_ids if vid not in existing]
    already_present = len(unique_ids) - len(pending)
    if limit is not None and limit >= 0:
        pending = pending[:limit]
    _log_playlist_quota(len(pending))
    logger.info(
        "Playlist %s: requested=%d already_present=%d to_add=%d",
        pid,
        len(unique_ids),
        already_present,
        len(pending),
    )
    if not execute:
        return ApplySummary(total=len(unique_ids), updated=0, skipped=len(unique_ids), failed=0)
    service = yt_client.get_service()
    added = 0
    failed = 0
    for vid in pending:
        try:
            insert_playlist_item(service, pid, vid)
            added += 1
        except YouTubeApiError as exc:
            logger.warning("Insert failed for %s -> %s: %s", vid, pid, exc)
            failed += 1
    return ApplySummary(
        total=len(unique_ids), updated=added, skipped=already_present, failed=failed
    )
