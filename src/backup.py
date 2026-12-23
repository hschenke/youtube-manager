"""Pre-write JSON backup, quota estimation, and diff helpers."""

import difflib
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.exceptions import ValidationError
from src.models import QuotaEstimate
from src.validators import ensure_safe_path

logger = logging.getLogger(__name__)

DEFAULT_BACKUP_DIR = Path("backups")
DEFAULT_DAILY_QUOTA = 10_000
QUOTA_COSTS: dict[str, int] = {
    "videos.list": 1,
    "playlistItems.list": 1,
    "playlists.list": 1,
    "channels.list": 1,
    "videos.update": 50,
    "videos.delete": 50,
    "playlists.update": 50,
    "playlistItems.insert": 50,
    "thumbnails.set": 50,
}
ACTION_SLUG_RE = re.compile(r"^[a-z0-9_-]{1,40}$")


def estimate_quota(
    operation: str, item_count: int, daily_limit: int = DEFAULT_DAILY_QUOTA
) -> QuotaEstimate:
    """Estimate YouTube Data API quota units for a batch operation."""
    if item_count < 0:
        raise ValidationError(f"item_count must be >= 0, got {item_count}")
    if operation not in QUOTA_COSTS:
        allowed = ", ".join(sorted(QUOTA_COSTS))
        raise ValidationError(f"Unknown quota operation '{operation}'. Allowed: {allowed}")
    units_per_item = QUOTA_COSTS[operation]
    total_units = item_count * units_per_item
    return QuotaEstimate(
        operation=operation,
        item_count=item_count,
        units_per_item=units_per_item,
        total_units=total_units,
        daily_limit=daily_limit,
        fits_daily_quota=total_units <= daily_limit,
    )


def save_json_utf8(path: Path, payload: dict[str, Any]) -> Path:
    """Write JSON payload encoded as UTF-8 without BOM."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return path.resolve()


def create_snippet_backup(
    records: list[dict[str, Any]],
    action: str,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
) -> Path:
    """Persist pre-write video snippets to a timestamped UTF-8 JSON backup."""
    if not ACTION_SLUG_RE.fullmatch(action):
        raise ValidationError(
            f"Invalid backup action slug '{action}'. Use lowercase letters, digits, '-' or '_'."
        )
    backup_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    timestamp = now.strftime("%Y%m%d_%H%M%S")
    target = ensure_safe_path(backup_dir / f"{timestamp}_{action}.json", backup_dir)
    payload: dict[str, Any] = {
        "created_at_utc": now.isoformat(),
        "action": action,
        "count": len(records),
        "items": records,
    }
    saved = save_json_utf8(target, payload)
    logger.info("Saved pre-write backup (%d items) to %s", len(records), saved)
    return saved


def format_unified_diff(before: str, after: str, label: str) -> str:
    """Return a readable unified diff between two text values."""
    diff_lines = difflib.unified_diff(
        before.splitlines(),
        after.splitlines(),
        fromfile=f"{label} (before)",
        tofile=f"{label} (after)",
        lineterm="",
    )
    return "\n".join(diff_lines)
