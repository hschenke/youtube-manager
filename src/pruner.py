"""Verified YouTube Shorts pruning helpers with pre-delete backup."""

import logging
from pathlib import Path
from typing import Any

from src.audio_fetcher import list_video_ids_from_source
from src.backup import DEFAULT_BACKUP_DIR, create_snippet_backup, estimate_quota
from src.exceptions import ValidationError, YouTubeManagerError
from src.inventory import filter_videos, parse_channel_video
from src.models import ApplySummary, ChannelVideo
from src.validators import build_channel_shorts_url
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def fetch_official_short_ids(channel_id: str) -> set[str]:
    """Fetch official Short video IDs from the channel /shorts tab (0 API quota)."""
    url = build_channel_shorts_url(channel_id)
    ids = list_video_ids_from_source(url, limit=None)
    logger.info("Fetched %d official Short IDs from %s", len(ids), url)
    return set(ids)


def hydrate_missing_shorts(
    videos: list[ChannelVideo],
    short_ids: set[str],
    yt_client: YouTubeClient | None,
) -> list[ChannelVideo]:
    """Fetch official Shorts missing from the channel uploads playlist via videos.list."""
    known_ids = {video.video_id for video in videos if video.video_id}
    missing = sorted(short_ids - known_ids)
    if not missing:
        return videos
    if yt_client is None:
        logger.warning(
            "%d official Short IDs missing from inventory; "
            "cannot hydrate without YouTubeClient",
            len(missing),
        )
        return videos
    raw_items = yt_client.get_videos_batch(missing)
    hydrated = [parse_channel_video(item) for item in raw_items]
    logger.info(
        "Hydrated %d/%d official Shorts missing from uploads playlist",
        len(hydrated),
        len(missing),
    )
    return [*videos, *hydrated]


def find_low_view_shorts(
    videos: list[ChannelVideo],
    short_ids: set[str],
    *,
    max_views: int = 99,
    privacy: str = "public",
) -> list[ChannelVideo]:
    """Return deduplicated verified Shorts with view_count <= max_views, lowest views first."""
    if max_views < 0:
        raise ValidationError(f"max_views must be >= 0, got {max_views}")
    unique = list({video.video_id: video for video in videos if video.video_id}.values())
    filtered = filter_videos(unique, privacy=privacy)
    targets = [
        video
        for video in filtered
        if video.video_id in short_ids and video.view_count <= max_views
    ]
    return sorted(targets, key=lambda v: (v.view_count, v.published_at))


def _log_prune_targets(targets: list[ChannelVideo]) -> None:
    for idx, video in enumerate(targets, 1):
        logger.info(
            "%2d. %s | %4d views | %2ss | %s | %s",
            idx,
            video.video_id,
            video.view_count,
            "?" if video.duration_sec is None else video.duration_sec,
            video.published_at[:10],
            video.title,
        )


def _backup_before_delete(
    targets: list[ChannelVideo], yt_client: YouTubeClient, backup_dir: Path | None
) -> tuple[list[ChannelVideo], int]:
    pending: list[ChannelVideo] = []
    records: list[dict[str, Any]] = []
    failed = 0
    for video in targets:
        try:
            snippet = yt_client.get_video_snippet(video.video_id)
            pending.append(video)
            records.append({"video_id": video.video_id, "snippet": snippet})
        except YouTubeManagerError as exc:
            logger.warning("Read failed for %s: %s", video.video_id, exc)
            failed += 1
    if records and backup_dir is not None:
        create_snippet_backup(records, action="prune_delete", backup_dir=backup_dir)
    return pending, failed


def execute_prune(
    targets: list[ChannelVideo],
    yt_client: YouTubeClient | None,
    *,
    execute: bool = False,
    backup_dir: Path | None = DEFAULT_BACKUP_DIR,
) -> ApplySummary:
    """Preview or permanently delete verified low-view Shorts with pre-delete backup."""
    quota = estimate_quota("videos.delete", len(targets))
    logger.info(
        "Estimated delete quota: %d units for %d Shorts (daily limit %d)",
        quota.total_units,
        quota.item_count,
        quota.daily_limit,
    )
    if not quota.fits_daily_quota:
        logger.warning("Estimated quota exceeds daily limit; consider --limit to batch deletes.")
    _log_prune_targets(targets)
    if not execute:
        return ApplySummary(total=len(targets), updated=len(targets), skipped=0, failed=0)
    if yt_client is None:
        raise YouTubeManagerError("YouTubeClient is required when execute=True")
    pending, failed = _backup_before_delete(targets, yt_client, backup_dir)
    deleted = 0
    for video in pending:
        try:
            yt_client.delete_video(video.video_id)
            deleted += 1
        except YouTubeManagerError as exc:
            logger.warning("Delete failed for %s: %s", video.video_id, exc)
            failed += 1
    return ApplySummary(total=len(targets), updated=deleted, skipped=0, failed=failed)
