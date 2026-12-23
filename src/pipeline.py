"""End-to-end scan and apply orchestration pipelines."""

import asyncio
import logging
import tempfile
from collections.abc import Callable
from pathlib import Path

from src.audio_fetcher import download_audio, fetch_video_metadata
from src.backup import create_snippet_backup, estimate_quota
from src.description import extract_existing_music, inject_music_credit
from src.exceptions import YouTubeManagerError
from src.models import ApplySummary, ScanRow, TrackMatch, VideoItem
from src.recognizer import DEFAULT_DELAY_SEC, ShazamRecognizer
from src.validators import ensure_safe_path
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)

LOCAL_MEDIA_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".mp3", ".wav", ".m4a"})
CHECKPOINT_INTERVAL = 5


def _make_row(
    video_id: str, url: str, title: str, status: str, *,
    match: TrackMatch | None = None, existing: str = "", apply: str = "no", notes: str = "",
) -> ScanRow:
    return ScanRow(
        video_id=video_id, url=url, title=title, status=status,
        artist=match.artist if match else "", track_title=match.title if match else "",
        music_credit=match.credit if match else "",
        sample_offset_sec=str(match.offset_sec) if match else "",
        has_existing_music=bool(existing), existing_music=existing, apply=apply, notes=notes,
    )


async def _scan_single_youtube_video(
    video_id: str, recognizer: ShazamRecognizer, only_missing_music: bool, delay_sec: float,
    cookies_from_browser: str | None = None, cookies_file: Path | None = None,
    preloaded_item: VideoItem | None = None,
) -> ScanRow:
    item = preloaded_item or fetch_video_metadata(video_id, cookies_from_browser, cookies_file)
    existing = extract_existing_music(item.description) or ""
    if existing and only_missing_music:
        return _make_row(
            item.video_id, item.url, item.title, "skipped_existing",
            existing=existing, notes="Existing Music credit preserved",
        )
    with tempfile.TemporaryDirectory(prefix="yt_manager_") as tmp:
        work_dir = Path(tmp)
        audio_path = download_audio(video_id, work_dir, cookies_from_browser, cookies_file)
        match = await recognizer.recognize_audio_file(
            audio_path, item.duration_sec, work_dir, delay_sec
        )
    if match is None:
        return _make_row(
            item.video_id, item.url, item.title, "no_match",
            existing=existing, notes="No Shazam match found",
        )
    notes = "Matched via Shazam" if not existing else "Matched (existing credit present)"
    return _make_row(
        item.video_id, item.url, item.title, "matched",
        match=match, existing=existing, apply="no" if existing else "yes", notes=notes,
    )


async def _scan_youtube_async(
    video_ids: list[str], recognizer: ShazamRecognizer, only_missing_music: bool,
    delay_sec: float, cookies_from_browser: str | None = None, cookies_file: Path | None = None,
    preloaded_items: dict[str, VideoItem] | None = None,
    on_checkpoint: Callable[[list[ScanRow]], None] | None = None,
) -> list[ScanRow]:
    rows: list[ScanRow] = []
    for idx, video_id in enumerate(video_ids):
        logger.info("Scanning video %d/%d: %s", idx + 1, len(video_ids), video_id)
        try:
            row = await _scan_single_youtube_video(
                video_id, recognizer, only_missing_music, delay_sec, cookies_from_browser,
                cookies_file, preloaded_item=(preloaded_items or {}).get(video_id),
            )
        except YouTubeManagerError as exc:
            logger.warning("Failed scanning %s: %s", video_id, exc)
            row = _make_row(
                video_id, f"https://www.youtube.com/watch?v={video_id}", "", "error",
                notes=str(exc)[:200],
            )
        rows.append(row)
        if on_checkpoint and ((idx + 1) % CHECKPOINT_INTERVAL == 0 or idx + 1 == len(video_ids)):
            on_checkpoint(list(rows))
        if idx + 1 < len(video_ids) and delay_sec > 0:
            await asyncio.sleep(delay_sec)
    return rows


def scan_youtube_videos(
    video_ids: list[str], recognizer: ShazamRecognizer,
    only_missing_music: bool = True, delay_sec: float = DEFAULT_DELAY_SEC,
    cookies_from_browser: str | None = None, cookies_file: Path | None = None,
    preloaded_items: dict[str, VideoItem] | None = None,
    on_checkpoint: Callable[[list[ScanRow]], None] | None = None,
) -> list[ScanRow]:
    """Scan YouTube videos and return review rows."""
    return asyncio.run(_scan_youtube_async(
        video_ids, recognizer, only_missing_music, delay_sec, cookies_from_browser,
        cookies_file, preloaded_items=preloaded_items, on_checkpoint=on_checkpoint,
    ))


async def _scan_one_local_file(
    media_path: Path, directory: Path, recognizer: ShazamRecognizer, delay_sec: float
) -> ScanRow:
    safe_path = ensure_safe_path(media_path, directory)
    try:
        with tempfile.TemporaryDirectory(prefix="yt_local_") as tmp:
            match = await recognizer.recognize_audio_file(safe_path, None, Path(tmp), delay_sec)
        return _make_row(
            "", str(safe_path), safe_path.stem, "matched" if match else "no_match",
            match=match, notes="Local media file scan",
        )
    except YouTubeManagerError as exc:
        logger.warning("Failed scanning %s: %s", safe_path.name, exc)
        return _make_row("", str(safe_path), safe_path.stem, "error", notes=str(exc)[:200])


async def _scan_local_async(
    directory: Path, recognizer: ShazamRecognizer, delay_sec: float
) -> list[ScanRow]:
    files = sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in LOCAL_MEDIA_EXTENSIONS
    )
    rows: list[ScanRow] = []
    for idx, media_path in enumerate(files):
        logger.info("Scanning local file %d/%d: %s", idx + 1, len(files), media_path.name)
        rows.append(await _scan_one_local_file(media_path, directory, recognizer, delay_sec))
        if idx + 1 < len(files) and delay_sec > 0:
            await asyncio.sleep(delay_sec)
    return rows


def scan_local_files(
    directory: Path, recognizer: ShazamRecognizer, delay_sec: float = DEFAULT_DELAY_SEC
) -> list[ScanRow]:
    """Scan local audio/video files in directory and return review rows."""
    return asyncio.run(_scan_local_async(directory, recognizer, delay_sec))


def _prepare_apply_batch(
    candidates: list[ScanRow], yt_client: YouTubeClient, overwrite: bool
) -> tuple[list[tuple[ScanRow, dict[str, object], str]], int, int]:
    pending: list[tuple[ScanRow, dict[str, object], str]] = []
    skipped = failed = 0
    for row in candidates:
        try:
            snippet = yt_client.get_video_snippet(row.video_id)
            new_desc, changed = inject_music_credit(
                str(snippet.get("description") or ""), row.music_credit, overwrite=overwrite
            )
        except YouTubeManagerError as exc:
            logger.warning("Read failed for %s: %s", row.video_id, exc)
            failed += 1
            continue
        if not changed:
            logger.info("Skipped %s: Music credit already present", row.video_id)
            skipped += 1
            continue
        pending.append((row, snippet, new_desc))
    return pending, skipped, failed


def apply_csv_updates(
    rows: list[ScanRow], yt_client: YouTubeClient | None,
    execute: bool = False, overwrite: bool = False, backup_dir: Path | None = None,
) -> ApplySummary:
    """Apply approved Music credits from CSV rows (dry-run unless execute=True)."""
    candidates = [
        r for r in rows
        if r.apply.strip().lower() == "yes" and r.music_credit.strip() and r.video_id
    ]
    quota = estimate_quota("videos.update", len(candidates))
    logger.info(
        "Estimated write quota: %d units for %d videos (daily limit %d)",
        quota.total_units, quota.item_count, quota.daily_limit,
    )
    skipped = len(rows) - len(candidates)
    if not execute:
        for row in candidates:
            logger.info("[DRY-RUN] %s -> Music: %s", row.video_id, row.music_credit)
        return ApplySummary(total=len(rows), updated=len(candidates), skipped=skipped, failed=0)
    if yt_client is None:
        raise YouTubeManagerError("YouTubeClient is required when execute=True")
    pending, extra_skipped, failed = _prepare_apply_batch(candidates, yt_client, overwrite)
    skipped += extra_skipped
    if pending and backup_dir is not None:
        records = [{"video_id": r.video_id, "snippet": sn} for r, sn, _ in pending]
        create_snippet_backup(records, action="apply", backup_dir=backup_dir)
    updated = 0
    for row, _, new_desc in pending:
        try:
            yt_client.update_video_description(row.video_id, new_desc)
            updated += 1
        except YouTubeManagerError as exc:
            logger.warning("Update failed for %s: %s", row.video_id, exc)
            failed += 1
    return ApplySummary(total=len(rows), updated=updated, skipped=skipped, failed=failed)
