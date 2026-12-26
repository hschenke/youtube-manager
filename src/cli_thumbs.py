"""CLI subcommand for generating styled 4K-frame YouTube thumbnails."""

import argparse
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from src.exceptions import AudioFetchError, ValidationError
from src.thumbnail_maker import (
    DEFAULT_THUMBS_DIR,
    ThumbnailSpec,
    build_thumb_filename,
    extract_best_frame,
    extract_collage_frames,
    load_thumbnail_specs,
    render_thumbnail,
)

logger = logging.getLogger(__name__)
DEFAULT_DELAY_SEC = 2.5


def _stage_cookies_copy(cookies_file: Path | None, work_dir: Path) -> Path | None:
    """Copy cookies file into work_dir so yt-dlp never mutates the original."""
    if cookies_file is None:
        return None
    if not cookies_file.is_file():
        raise AudioFetchError(f"Cookies file not found: {cookies_file}")
    staged = work_dir / "cookies.txt"
    shutil.copy2(cookies_file, staged)
    return staged


def _render_single_thumbnail(
    spec: ThumbnailSpec,
    out_path: Path,
    cookies_from_browser: str | None,
    cookies_file: Path | None,
) -> None:
    """Extract frame(s) using a staged cookies copy and render one thumbnail."""
    with tempfile.TemporaryDirectory(prefix="yt_thumb_") as tmp:
        work_dir = Path(tmp)
        staged_cookies = _stage_cookies_copy(cookies_file, work_dir)
        if spec.collage_secs:
            frame = extract_collage_frames(
                spec.video_id,
                work_dir,
                spec.collage_secs,
                cookies_from_browser=cookies_from_browser,
                cookies_file=staged_cookies,
            )
        else:
            frame = extract_best_frame(
                spec.video_id,
                work_dir,
                duration_sec=spec.duration_sec,
                night_mode=spec.night_mode,
                frame_sec=spec.frame_sec,
                cookies_from_browser=cookies_from_browser,
                cookies_file=staged_cookies,
            )
    render_thumbnail(
        frame,
        spec.thumb_title,
        out_path,
        subtitle=spec.thumb_subtitle,
        night_mode=spec.night_mode,
        color_boost=spec.color_boost,
        style=spec.style,
        video_id=spec.video_id,
        callout=spec.callout,
        text_align=spec.text_align,
    )


def add_thumbs_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the make-thumbnails subcommand."""
    th_p = sub.add_parser(
        "make-thumbnails", help="Extract best video frames and render styled thumbnails"
    )
    th_p.add_argument("--input", type=Path, required=True, help="JSON spec list file")
    th_p.add_argument(
        "--output-dir", type=Path, default=DEFAULT_THUMBS_DIR, help="Output thumbnails dir"
    )
    th_p.add_argument("--limit", type=int, default=None, help="Max thumbnails to render")
    th_p.add_argument(
        "--resume", action="store_true", help="Skip videos whose thumbnail already exists"
    )
    th_p.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY_SEC,
        help="Seconds to pause between rendered videos",
    )
    th_p.add_argument(
        "--export-upload-json",
        type=Path,
        default=None,
        help="Optional path to write upload JSON for set-thumbnail --input",
    )
    th_p.add_argument("--cookies-from-browser", default=None, help="Browser for cookies")
    th_p.add_argument("--cookies", type=Path, default=None, help="Netscape cookies.txt path")


def handle_make_thumbnails(args: argparse.Namespace) -> int:
    """Render thumbnails for specs from JSON into output_dir."""
    delay = float(getattr(args, "delay", DEFAULT_DELAY_SEC))
    if delay < 0:
        raise ValidationError("--delay must be >= 0")
    specs = load_thumbnail_specs(args.input)
    if args.limit is not None:
        if args.limit < 1:
            raise ValidationError("--limit must be >= 1")
        specs = specs[: args.limit]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rendered = 0
    skipped = 0
    failed = 0
    had_network_call = False
    upload_rows: list[dict[str, str]] = []
    for idx, spec in enumerate(specs, start=1):
        out_path = args.output_dir / build_thumb_filename(spec.thumb_title, spec.video_id)
        if args.resume and out_path.is_file() and out_path.stat().st_size > 0:
            logger.info("[%d/%d] SKIP existing %s", idx, len(specs), out_path)
            upload_rows.append({"video_id": spec.video_id, "image_path": str(out_path)})
            skipped += 1
            continue
        if had_network_call and delay > 0:
            time.sleep(delay)
        had_network_call = True
        mode_tag = " [NIGHT]" if spec.night_mode else ""
        logger.info(
            "[%d/%d] Rendering %s (%s)%s",
            idx,
            len(specs),
            spec.video_id,
            spec.thumb_title,
            mode_tag,
        )
        try:
            _render_single_thumbnail(spec, out_path, args.cookies_from_browser, args.cookies)
            upload_rows.append({"video_id": spec.video_id, "image_path": str(out_path)})
            rendered += 1
            logger.info("Saved %s (%d KB)", out_path, out_path.stat().st_size // 1024)
        except (AudioFetchError, ValidationError, OSError) as exc:
            logger.error("Failed thumbnail for %s: %s", spec.video_id, exc)
            failed += 1
    if args.export_upload_json is not None:
        args.export_upload_json.parent.mkdir(parents=True, exist_ok=True)
        args.export_upload_json.write_text(
            json.dumps(upload_rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        logger.info(
            "Exported upload manifest (%d items): %s", len(upload_rows), args.export_upload_json
        )
    logger.info("make-thumbnails done: rendered=%d skipped=%d failed=%d", rendered, skipped, failed)
    return 1 if failed > 0 else 0
