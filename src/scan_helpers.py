"""Helpers for inventory-backed scanning and resumable CSV checkpointing."""

from pathlib import Path

from src.description import extract_existing_music
from src.inventory import filter_videos, load_inventory_json
from src.models import ScanRow, VideoItem
from src.storage import read_scan_rows


def video_items_from_inventory(
    path: Path,
    *,
    privacy: str = "public",
    only_missing_music: bool = True,
    limit: int | None = None,
    min_duration_sec: int | None = None,
) -> tuple[list[str], dict[str, VideoItem]]:
    """Build scan targets and preloaded metadata items from a local inventory JSON."""
    videos = filter_videos(load_inventory_json(path), privacy=privacy)
    if only_missing_music:
        videos = [v for v in videos if not extract_existing_music(v.description)]
    if min_duration_sec is not None:
        videos = [
            v for v in videos if v.duration_sec is not None and v.duration_sec >= min_duration_sec
        ]
    if limit is not None and limit > 0:
        videos = videos[:limit]
    video_ids: list[str] = []
    by_id: dict[str, VideoItem] = {}
    for v in videos:
        duration = float(v.duration_sec) if v.duration_sec is not None else None
        by_id[v.video_id] = VideoItem(
            video_id=v.video_id,
            title=v.title,
            url=v.url,
            description=v.description,
            duration_sec=duration,
        )
        video_ids.append(v.video_id)
    return video_ids, by_id


def load_resumable_rows(csv_path: Path) -> tuple[dict[str, ScanRow], set[str]]:
    """Load existing CSV rows and return IDs that completed without error."""
    if not csv_path.is_file():
        return {}, set()
    rows = read_scan_rows(csv_path)
    by_id = {row.video_id: row for row in rows if row.video_id}
    completed_ids = {vid for vid, row in by_id.items() if row.status != "error"}
    return by_id, completed_ids


def merge_scan_rows(
    existing_by_id: dict[str, ScanRow], new_rows: list[ScanRow]
) -> list[ScanRow]:
    """Merge newly scanned rows over existing rows while keeping local-file rows."""
    merged = dict(existing_by_id)
    local_rows: list[ScanRow] = []
    for row in new_rows:
        if row.video_id:
            merged[row.video_id] = row
        else:
            local_rows.append(row)
    return [*merged.values(), *local_rows]
