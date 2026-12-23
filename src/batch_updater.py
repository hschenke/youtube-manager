"""Load and apply validated batch title/description/tags updates safely."""

import csv
import json
import logging
from pathlib import Path
from typing import Any

from src.backup import (
    DEFAULT_BACKUP_DIR,
    create_snippet_backup,
    estimate_quota,
    format_unified_diff,
)
from src.exceptions import ValidationError, YouTubeApiError
from src.models import ApplySummary, BatchUpdateItem
from src.validators import parse_video_id
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def _parse_json_entry(entry: Any, index: int) -> BatchUpdateItem:
    if not isinstance(entry, dict) or "video_id" not in entry:
        raise ValidationError(f"Batch update entry {index} must be an object with 'video_id'.")
    video_id = parse_video_id(str(entry["video_id"]))
    title = entry.get("title")
    description = entry.get("description")
    raw_tags = entry.get("tags")
    if title is not None and not isinstance(title, str):
        raise ValidationError(f"Entry {video_id}: 'title' must be a string or null.")
    if description is not None and not isinstance(description, str):
        raise ValidationError(f"Entry {video_id}: 'description' must be a string or null.")
    tags: tuple[str, ...] | None = None
    if raw_tags is not None:
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            raise ValidationError(f"Entry {video_id}: 'tags' must be a list of strings or null.")
        tags = tuple(tag.strip() for tag in raw_tags if tag.strip())
    return BatchUpdateItem(video_id=video_id, title=title, description=description, tags=tags)


def _load_json_updates(path: Path) -> list[BatchUpdateItem]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Failed to read batch update JSON '{path}': {exc}") from exc
    raw_items = payload.get("updates") if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list):
        raise ValidationError("Batch update JSON must be a list or an object with 'updates'.")
    return [_parse_json_entry(entry, idx) for idx, entry in enumerate(raw_items)]


def _load_csv_updates(path: Path) -> list[BatchUpdateItem]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "video_id" not in reader.fieldnames:
                raise ValidationError("Batch update CSV must include a 'video_id' column.")
            items: list[BatchUpdateItem] = []
            for row in reader:
                video_id = parse_video_id((row.get("video_id") or "").strip())
                raw_title = row.get("title") or ""
                raw_desc = row.get("description") or ""
                raw_tags = row.get("tags") or ""
                title = raw_title.strip() or None
                description = raw_desc if raw_desc.strip() else None
                tags = tuple(t.strip() for t in raw_tags.split("|") if t.strip()) or None
                items.append(
                    BatchUpdateItem(
                        video_id=video_id, title=title, description=description, tags=tags
                    )
                )
            return items
    except OSError as exc:
        raise ValidationError(f"Failed to read batch update CSV '{path}': {exc}") from exc


def load_batch_updates(path: Path) -> list[BatchUpdateItem]:
    """Load batch update items from a UTF-8 JSON or CSV file."""
    if not path.is_file():
        raise ValidationError(f"Batch update file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _load_json_updates(path)
    if suffix == ".csv":
        return _load_csv_updates(path)
    raise ValidationError(f"Unsupported batch update file format '{suffix}'. Use .json or .csv.")


def _diff_item(
    item: BatchUpdateItem, snippet: dict[str, Any]
) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    if item.title is not None and item.title != str(snippet.get("title") or ""):
        changes["title"] = item.title
    if item.description is not None and item.description != str(snippet.get("description") or ""):
        changes["description"] = item.description
    if item.tags is not None:
        current_tags = tuple(str(t) for t in (snippet.get("tags") or []))
        if item.tags != current_tags:
            changes["tags"] = list(item.tags)
    return changes


def _log_item_diff(video_id: str, snippet: dict[str, Any], changes: dict[str, Any]) -> None:
    if "title" in changes:
        old_title = str(snippet.get("title") or "")
        logger.info("\n%s", format_unified_diff(old_title, changes["title"], f"{video_id}:title"))
    if "description" in changes:
        old_desc = str(snippet.get("description") or "")
        diff = format_unified_diff(old_desc, changes["description"], f"{video_id}:description")
        logger.info("\n%s", diff)
    if "tags" in changes:
        old_tags = ", ".join(str(t) for t in (snippet.get("tags") or []))
        new_tags = ", ".join(changes["tags"])
        logger.info("\n%s", format_unified_diff(old_tags, new_tags, f"{video_id}:tags"))


def _plan_pending(
    updates: list[BatchUpdateItem],
    by_id: dict[str, dict[str, Any]],
    max_diff_preview: int,
) -> tuple[list[tuple[str, dict[str, Any], dict[str, Any]]], int, int]:
    pending: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    skipped = 0
    failed = 0
    for item in updates:
        snippet = by_id.get(item.video_id)
        if snippet is None:
            logger.error("Video not found or inaccessible via API: %s", item.video_id)
            failed += 1
            continue
        changes = _diff_item(item, snippet)
        if not changes:
            skipped += 1
            continue
        if len(pending) < max(0, max_diff_preview):
            _log_item_diff(item.video_id, snippet, changes)
        pending.append((item.video_id, snippet, changes))
    return pending, skipped, failed


def apply_batch_updates(
    updates: list[BatchUpdateItem],
    yt_client: YouTubeClient,
    *,
    execute: bool = False,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
    max_diff_preview: int = 5,
) -> ApplySummary:
    """Preview or execute validated batch snippet updates with pre-write backup."""
    if not updates:
        return ApplySummary(total=0, updated=0, skipped=0, failed=0)
    raw_items = yt_client.get_videos_batch([u.video_id for u in updates])
    by_id = {str(raw["id"]): dict(raw.get("snippet") or {}) for raw in raw_items}
    pending, skipped, failed = _plan_pending(updates, by_id, max_diff_preview)
    quota = estimate_quota("videos.update", len(pending))
    logger.info(
        "Estimated write quota: %d units for %d videos (daily limit %d)",
        quota.total_units,
        quota.item_count,
        quota.daily_limit,
    )
    if not execute:
        return ApplySummary(
            total=len(updates), updated=0, skipped=skipped + len(pending), failed=failed
        )
    if pending:
        records = [{"video_id": vid, "snippet": snip} for vid, snip, _ in pending]
        create_snippet_backup(records, action="batch_update", backup_dir=backup_dir)
    updated = 0
    for video_id, _, changes in pending:
        try:
            yt_client.update_video_snippet(
                video_id,
                title=changes.get("title"),
                description=changes.get("description"),
                tags=changes.get("tags"),
            )
            updated += 1
        except YouTubeApiError as exc:
            logger.warning("Update failed for %s: %s", video_id, exc)
            failed += 1
    return ApplySummary(total=len(updates), updated=updated, skipped=skipped, failed=failed)
