"""YouTube playlist snippet updates and thumbnail upload helpers."""

import csv
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from src.backup import (
    DEFAULT_BACKUP_DIR,
    create_snippet_backup,
    estimate_quota,
    format_unified_diff,
)
from src.exceptions import ValidationError, YouTubeApiError
from src.validators import parse_playlist_id, parse_video_id

logger = logging.getLogger(__name__)

MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
ALLOWED_THUMBNAIL_EXTS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
MUTABLE_PLAYLIST_KEYS = ("title", "description", "defaultLanguage")


@dataclass(frozen=True)
class PlaylistUpdateResult:
    """Outcome of a single playlist snippet preview or update."""

    playlist_id: str
    changed: bool
    before_title: str
    after_title: str
    before_description: str
    after_description: str
    backup_path: Path | None


@dataclass(frozen=True)
class ThumbnailJob:
    """Validated thumbnail upload task for one YouTube video."""

    video_id: str
    image_path: Path


@dataclass(frozen=True)
class ThumbnailBatchSummary:
    """Summary counters for a thumbnail upload preview or execution."""

    total: int
    uploaded: int
    skipped: int
    failed: int


def get_playlist_snippet(service: Any, playlist_id: str) -> dict[str, Any]:
    """Fetch the current snippet dictionary for a YouTube playlist."""
    pid = parse_playlist_id(playlist_id)
    try:
        response = service.playlists().list(part="snippet", id=pid).execute()
    except HttpError as exc:
        raise YouTubeApiError(f"YouTube API playlist read failed for {pid}: {exc}") from exc
    items = response.get("items") or []
    if not items:
        raise YouTubeApiError(f"Playlist not found or inaccessible via API: {pid}")
    return dict(items[0]["snippet"])


def _compute_playlist_description(
    current: str,
    description: str | None,
    append_description: str | None,
) -> str:
    if description is not None:
        return description
    if append_description is None:
        return current
    addition = append_description.strip()
    if not addition or addition in current:
        return current
    if not current.strip():
        return addition
    return f"{current.rstrip()}\n\n{addition}"


def update_playlist_snippet(
    service: Any,
    playlist_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    append_description: str | None = None,
    execute: bool = False,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
) -> PlaylistUpdateResult:
    """Preview or apply playlist title/description updates with pre-write backup."""
    pid = parse_playlist_id(playlist_id)
    current = get_playlist_snippet(service, pid)
    before_title = str(current.get("title") or "")
    before_desc = str(current.get("description") or "")
    after_title = title if title is not None else before_title
    after_desc = _compute_playlist_description(before_desc, description, append_description)
    changed = (after_title != before_title) or (after_desc != before_desc)
    quota = estimate_quota("playlists.update", 1 if changed else 0)
    logger.info(
        "Estimated write quota: %d units for %d playlist (daily limit %d)",
        quota.total_units,
        quota.item_count,
        quota.daily_limit,
    )
    if after_title != before_title:
        logger.info("\n%s", format_unified_diff(before_title, after_title, f"{pid} title"))
    if after_desc != before_desc:
        logger.info("\n%s", format_unified_diff(before_desc, after_desc, f"{pid} description"))
    backup_path: Path | None = None
    if changed and execute:
        backup_path = create_snippet_backup(
            [{"playlist_id": pid, "snippet": current}],
            action="playlist_update",
            backup_dir=backup_dir,
        )
        payload = {key: current[key] for key in MUTABLE_PLAYLIST_KEYS if key in current}
        payload["title"] = after_title
        payload["description"] = after_desc
        try:
            service.playlists().update(
                part="snippet", body={"id": pid, "snippet": payload}
            ).execute()
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API playlist update failed for {pid}: {exc}") from exc
        logger.info("Updated playlist snippet on YouTube: %s", pid)
    return PlaylistUpdateResult(
        playlist_id=pid,
        changed=changed,
        before_title=before_title,
        after_title=after_title,
        before_description=before_desc,
        after_description=after_desc,
        backup_path=backup_path,
    )


def validate_thumbnail_file(image_path: Path) -> str:
    """Validate thumbnail format/size against YouTube API limits and return MIME type."""
    if not image_path.exists() or not image_path.is_file():
        raise ValidationError(f"Thumbnail file does not exist: {image_path}")
    mime = ALLOWED_THUMBNAIL_EXTS.get(image_path.suffix.lower())
    if mime is None:
        allowed = ", ".join(sorted(ALLOWED_THUMBNAIL_EXTS))
        raise ValidationError(f"Unsupported thumbnail format '{image_path.suffix}'. Use: {allowed}")
    size = image_path.stat().st_size
    if size <= 0:
        raise ValidationError(f"Thumbnail file is empty: {image_path}")
    if size > MAX_THUMBNAIL_BYTES:
        raise ValidationError(
            f"Thumbnail exceeds 2 MB limit ({size} bytes): {image_path}"
        )
    return mime


def set_video_thumbnail(
    service: Any,
    video_id: str,
    image_path: Path,
    *,
    execute: bool = False,
) -> bool:
    """Validate and optionally upload a custom thumbnail for a YouTube video."""
    vid = parse_video_id(video_id)
    mime = validate_thumbnail_file(image_path)
    if not execute:
        logger.info("[DRY-RUN] thumbnail %s <- %s (%s)", vid, image_path, mime)
        return True
    if service is None:
        raise ValidationError("YouTube API service is required when execute=True.")
    media = MediaFileUpload(str(image_path), mimetype=mime, resumable=False)
    try:
        service.thumbnails().set(videoId=vid, media_body=media).execute()
    except HttpError as exc:
        raise YouTubeApiError(f"YouTube API thumbnail upload failed for {vid}: {exc}") from exc
    logger.info("Uploaded thumbnail for %s: %s", vid, image_path)
    return True


def _parse_job_record(raw: dict[str, Any], index: int) -> ThumbnailJob:
    video_raw = str(raw.get("video_id") or "").strip()
    image_raw = str(raw.get("image_path") or "").strip()
    if not video_raw or not image_raw:
        raise ValidationError(f"Row {index} must contain non-empty video_id and image_path.")
    return ThumbnailJob(video_id=parse_video_id(video_raw), image_path=Path(image_raw))


def load_thumbnail_batch(path: Path) -> list[ThumbnailJob]:
    """Load thumbnail upload jobs from a UTF-8 JSON list or CSV file."""
    if not path.is_file():
        raise ValidationError(f"Thumbnail batch file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValidationError("Thumbnail JSON batch must be a list of objects.")
        return [_parse_job_record(item, idx) for idx, item in enumerate(data, start=1)]
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            return [_parse_job_record(row, idx) for idx, row in enumerate(reader, start=1)]
    raise ValidationError(f"Unsupported thumbnail batch extension '{suffix}'. Use .json or .csv.")


def apply_thumbnail_batch(
    jobs: list[ThumbnailJob],
    service: Any | None,
    *,
    execute: bool = False,
) -> ThumbnailBatchSummary:
    """Validate and optionally upload a batch of thumbnails with quota logging."""
    quota = estimate_quota("thumbnails.set", len(jobs))
    logger.info(
        "Estimated write quota: %d units for %d thumbnails (daily limit %d)",
        quota.total_units,
        quota.item_count,
        quota.daily_limit,
    )
    uploaded = 0
    failed = 0
    for job in jobs:
        try:
            set_video_thumbnail(service, job.video_id, job.image_path, execute=execute)
            uploaded += 1
        except (ValidationError, YouTubeApiError) as exc:
            logger.error("Thumbnail failed for %s: %s", job.video_id, exc)
            failed += 1
    return ThumbnailBatchSummary(
        total=len(jobs),
        uploaded=uploaded,
        skipped=0,
        failed=failed,
    )
