"""Safe branding and regex batch cleanup for video titles and descriptions."""

import logging
import re
from pathlib import Path
from typing import Any

from src.backup import (
    DEFAULT_BACKUP_DIR,
    create_snippet_backup,
    estimate_quota,
    format_unified_diff,
)
from src.description import inject_music_credit, normalize_music_header
from src.exceptions import ValidationError, YouTubeManagerError
from src.models import ApplySummary, ChannelVideo, CleanChange
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)

ALLOWED_CLEAN_FIELDS = frozenset({"description", "title", "both"})
BIDI_NOISE_RE = re.compile(r"[\u200e\u200f\u2066-\u2069\u00a0]")
BRANDING_DESC_LINE_RE = re.compile(
    r"(?i)^(?:all:\s*)?(?:https?://(?:www\.)?youtube\.com/)?(?:@|#)?(?:holgithegreat|holgisnet)\s*$"
)
BRANDING_INLINE_RE = re.compile(
    r"(?i)(?:\s*-\s*more\s+)?(?:https?://(?:www\.)?youtube\.com/)?"
    r"(?:@|#)?(?:holgithegreat|holgisnet)|\bholgi\b"
)
MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
MULTI_BLANK_RE = re.compile(r"\n{3,}")
TRAILING_SEP_RE = re.compile(r"[\s\-|]+$")


def _normalize_blank_lines(lines: list[str]) -> str:
    joined = MULTI_BLANK_RE.sub("\n\n", "\n".join(lines))
    return joined.rstrip("\n")


def clean_text_regex(
    text: str, pattern: str, replacement: str = "", *, ignore_case: bool = True
) -> str:
    """Apply a regex replacement line by line, dropping lines that become empty."""
    flags = re.IGNORECASE if ignore_case else 0
    try:
        compiled = re.compile(pattern, flags)
    except re.error as exc:
        raise ValidationError(f"Invalid regex pattern '{pattern}': {exc}") from exc
    out_lines: list[str] = []
    for line in text.splitlines():
        if compiled.search(line):
            cleaned = MULTI_SPACE_RE.sub(" ", compiled.sub(replacement, line)).strip()
            if cleaned:
                out_lines.append(cleaned)
        else:
            out_lines.append(line)
    return _normalize_blank_lines(out_lines)


def clean_branding_description(description: str) -> str:
    """Remove legacy handles/Holgi references while preserving Holli and all other content."""
    out_lines: list[str] = []
    for line in description.splitlines():
        normalized = BIDI_NOISE_RE.sub(" ", line).strip()
        if BRANDING_DESC_LINE_RE.fullmatch(normalized):
            continue
        if BRANDING_INLINE_RE.search(normalized):
            cleaned = MULTI_SPACE_RE.sub(" ", BRANDING_INLINE_RE.sub("", normalized)).strip()
            if cleaned:
                out_lines.append(cleaned)
        else:
            out_lines.append(line)
    return _normalize_blank_lines(out_lines)


def clean_branding_title(title: str) -> str:
    """Remove legacy handles/Holgi references from a title while preserving Holli."""
    if not BRANDING_INLINE_RE.search(title):
        return title
    cleaned = BIDI_NOISE_RE.sub(" ", title)
    cleaned = BRANDING_INLINE_RE.sub("", cleaned)
    cleaned = MULTI_SPACE_RE.sub(" ", cleaned).strip()
    return TRAILING_SEP_RE.sub("", cleaned).strip()


def _transform_pair(
    video: ChannelVideo, *, field: str, preset: str | None, pattern: str | None,
    replacement: str, ignore_case: bool, normalize_music: bool = False,
    music_credits: dict[str, str] | None = None,
) -> CleanChange:
    old_title, new_title = video.title, video.title
    old_desc, new_desc = video.description, video.description
    if field in {"title", "both"}:
        new_title = (
            clean_branding_title(old_title) if preset == "branding"
            else clean_text_regex(old_title, pattern or "", replacement, ignore_case=ignore_case)
        )
    if field in {"description", "both"}:
        new_desc = (
            clean_branding_description(old_desc) if preset == "branding"
            else clean_text_regex(old_desc, pattern or "", replacement, ignore_case=ignore_case)
        )
        if normalize_music:
            new_desc, _ = normalize_music_header(new_desc)
        if music_credits and video.video_id in music_credits:
            new_desc, _ = inject_music_credit(new_desc, music_credits[video.video_id], False)
    return CleanChange(video.video_id, old_title, new_title, old_desc, new_desc)


def plan_clean_changes(
    videos: list[ChannelVideo], *, field: str = "description", preset: str | None = None,
    pattern: str | None = None, replacement: str = "", ignore_case: bool = True,
    normalize_music: bool = False, music_credits: dict[str, str] | None = None,
) -> list[CleanChange]:
    """Compute CleanChange entries for all videos whose target field(s) would change."""
    if field not in ALLOWED_CLEAN_FIELDS:
        allowed = ", ".join(sorted(ALLOWED_CLEAN_FIELDS))
        raise ValidationError(f"Invalid clean field '{field}'. Allowed: {allowed}")
    if (preset is None) == (pattern is None):
        raise ValidationError("Specify exactly one of preset or pattern.")
    if preset is not None and preset != "branding":
        raise ValidationError(f"Unsupported clean preset: {preset}")
    changes = [
        _transform_pair(
            video, field=field, preset=preset, pattern=pattern, replacement=replacement,
            ignore_case=ignore_case, normalize_music=normalize_music, music_credits=music_credits,
        )
        for video in videos
    ]
    return [change for change in changes if change.changed]


def _log_diff_previews(changes: list[CleanChange], max_preview: int) -> None:
    for change in changes[: max(0, max_preview)]:
        if change.title_changed:
            diff_text = format_unified_diff(
                change.old_title, change.new_title, f"{change.video_id}:title"
            )
            logger.info("\n%s", diff_text)
        if change.description_changed:
            logger.info(
                "\n%s",
                format_unified_diff(
                    change.old_description, change.new_description, f"{change.video_id}:description"
                ),
            )


def _fetch_pending_snippets(
    changes: list[CleanChange], yt_client: YouTubeClient
) -> tuple[list[tuple[CleanChange, dict[str, Any]]], int]:
    pending: list[tuple[CleanChange, dict[str, Any]]] = []
    failed = 0
    for change in changes:
        try:
            snippet = yt_client.get_video_snippet(change.video_id)
            pending.append((change, snippet))
        except YouTubeManagerError as exc:
            logger.warning("Read failed for %s: %s", change.video_id, exc)
            failed += 1
    return pending, failed


def apply_clean_changes(
    changes: list[CleanChange],
    yt_client: YouTubeClient | None,
    *,
    execute: bool = False,
    backup_dir: Path | None = DEFAULT_BACKUP_DIR,
    max_diff_preview: int = 5,
) -> ApplySummary:
    """Preview or execute planned cleanup updates with quota check and pre-write backup."""
    quota = estimate_quota("videos.update", len(changes))
    logger.info(
        "Estimated write quota: %d units for %d videos (daily limit %d)",
        quota.total_units, quota.item_count, quota.daily_limit,
    )
    if not quota.fits_daily_quota:
        logger.warning("Estimated quota exceeds daily limit; consider --limit to batch updates.")
    _log_diff_previews(changes, max_diff_preview)
    if not execute:
        return ApplySummary(total=len(changes), updated=len(changes), skipped=0, failed=0)
    if yt_client is None:
        raise YouTubeManagerError("YouTubeClient is required when execute=True")
    pending, failed = _fetch_pending_snippets(changes, yt_client)
    if pending and backup_dir is not None:
        records = [{"video_id": ch.video_id, "snippet": sn} for ch, sn in pending]
        create_snippet_backup(records, action="clean", backup_dir=backup_dir)
    updated = 0
    for change, _ in pending:
        try:
            yt_client.update_video_snippet(
                change.video_id,
                title=change.new_title if change.title_changed else None,
                description=change.new_description if change.description_changed else None,
            )
            updated += 1
        except YouTubeManagerError as exc:
            logger.warning("Update failed for %s: %s", change.video_id, exc)
            failed += 1
    return ApplySummary(total=len(changes), updated=updated, skipped=0, failed=failed)
