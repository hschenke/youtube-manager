"""Command-line interface for youtube-manager."""

import argparse
import logging
from pathlib import Path

from dotenv import load_dotenv

from src.audio_fetcher import check_ffmpeg_available, list_video_ids_from_source
from src.backup import DEFAULT_BACKUP_DIR
from src.cli_batch import add_batch_update_parser, handle_batch_update
from src.cli_commands import (
    add_auth_parser,
    add_clean_parser,
    add_inventory_parser,
    handle_auth,
    handle_clean,
    handle_inventory,
)
from src.cli_media import (
    add_media_parsers,
    handle_add_to_playlist,
    handle_set_thumbnail,
    handle_update_playlist,
)
from src.cli_prune import add_prune_shorts_parser, handle_prune_shorts
from src.cli_thumbs import add_thumbs_parser, handle_make_thumbnails
from src.exceptions import ValidationError, YouTubeManagerError
from src.pipeline import apply_csv_updates, scan_local_files, scan_youtube_videos
from src.recognizer import DEFAULT_DELAY_SEC, ShazamRecognizer
from src.scan_helpers import load_resumable_rows, merge_scan_rows, video_items_from_inventory
from src.storage import read_scan_rows, write_scan_rows
from src.validators import parse_channel_url, parse_playlist_id, parse_video_id
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="youtube-manager",
        description="Recognize music in YouTube videos and update descriptions for free.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=True)
    add_auth_parser(sub)
    add_inventory_parser(sub)
    add_clean_parser(sub)
    add_prune_shorts_parser(sub)
    add_batch_update_parser(sub)
    add_media_parsers(sub)
    add_thumbs_parser(sub)
    _add_scan_parser(sub)
    _add_apply_parser(sub)
    return parser


def _add_scan_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    scan_p = sub.add_parser("scan", help="Scan videos or local files and export CSV")
    src_group = scan_p.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--videos", nargs="+", help="One or more video IDs or URLs")
    src_group.add_argument("--playlist", help="YouTube playlist ID or URL")
    src_group.add_argument("--channel", help="YouTube @handle or channel URL")
    src_group.add_argument("--from-inventory", type=Path, help="Load videos from inventory JSON")
    src_group.add_argument("--local-dir", type=Path, help="Local folder of media files")
    scan_p.add_argument("--limit", type=int, default=None, help="Max videos to scan")
    scan_p.add_argument("--min-duration", type=int, default=None, help="Min duration (sec)")
    scan_p.add_argument(
        "--privacy", choices=("all", "public", "unlisted", "private"), default="public",
        help="Privacy filter for --from-inventory",
    )
    scan_p.add_argument(
        "--resume", action="store_true", help="Skip videos already scanned (retries errors)"
    )
    scan_p.add_argument(
        "--output", type=Path, default=Path("music_matches.csv"), help="Output CSV file"
    )
    scan_p.add_argument(
        "--include-existing", action="store_true",
        help="Also scan videos that already have a Music credit",
    )
    scan_p.add_argument("--delay", type=float, default=DEFAULT_DELAY_SEC, help="Delay in seconds")
    scan_p.add_argument(
        "--cookies-from-browser", default=None, help="Browser for cookies (chrome/edge/firefox)"
    )
    scan_p.add_argument("--cookies", type=Path, default=None, help="Netscape cookies.txt path")


def _add_apply_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    apply_p = sub.add_parser("apply", help="Apply reviewed CSV credits to YouTube")
    apply_p.add_argument("--input", type=Path, default=Path("music_matches.csv"), help="Input CSV")
    apply_p.add_argument("--execute", action="store_true", help="Write changes (default dry-run)")
    apply_p.add_argument("--overwrite", action="store_true", help="Overwrite existing credits")
    apply_p.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Backup dir")
    apply_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    apply_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")


def _resolve_video_ids(args: argparse.Namespace) -> list[str]:
    if args.videos:
        return [parse_video_id(item) for item in args.videos]
    limit = args.limit if args.limit is not None else 10
    if args.playlist:
        url = f"https://www.youtube.com/playlist?list={parse_playlist_id(args.playlist)}"
        return list_video_ids_from_source(
            url, limit=limit, cookies_from_browser=args.cookies_from_browser,
            cookies_file=args.cookies,
        )
    if args.channel:
        return list_video_ids_from_source(
            parse_channel_url(args.channel), limit=limit,
            cookies_from_browser=args.cookies_from_browser, cookies_file=args.cookies,
        )
    raise ValidationError("No scan source specified")


def _handle_scan(args: argparse.Namespace) -> int:
    check_ffmpeg_available()
    recognizer = ShazamRecognizer()
    if args.local_dir:
        if not args.local_dir.is_dir():
            raise ValidationError(f"Directory does not exist: {args.local_dir}")
        rows = scan_local_files(args.local_dir, recognizer, delay_sec=args.delay)
        write_scan_rows(args.output, rows)
        matched = sum(1 for row in rows if row.status == "matched")
        logger.info("Wrote %d rows (%d matched) to %s", len(rows), matched, args.output)
        return 0
    if args.from_inventory:
        video_ids, preloaded = video_items_from_inventory(
            args.from_inventory, privacy=args.privacy,
            only_missing_music=not args.include_existing, limit=args.limit,
            min_duration_sec=args.min_duration,
        )
    else:
        video_ids, preloaded = _resolve_video_ids(args), None
    existing_by_id, completed = load_resumable_rows(args.output) if args.resume else ({}, set())
    if completed:
        video_ids = [vid for vid in video_ids if vid not in completed]
        logger.info("Resuming scan: %d completed, %d remaining", len(completed), len(video_ids))
    rows = scan_youtube_videos(
        video_ids, recognizer, only_missing_music=not args.include_existing, delay_sec=args.delay,
        cookies_from_browser=args.cookies_from_browser, cookies_file=args.cookies,
        preloaded_items=preloaded,
        on_checkpoint=lambda p: write_scan_rows(args.output, merge_scan_rows(existing_by_id, p)),
    )
    final_rows = merge_scan_rows(existing_by_id, rows)
    write_scan_rows(args.output, final_rows)
    matched = sum(1 for row in final_rows if row.status == "matched")
    logger.info("Wrote %d rows (%d matched) to %s", len(final_rows), matched, args.output)
    return 0


def _handle_apply(args: argparse.Namespace) -> int:
    rows = read_scan_rows(args.input)
    yt_client = (
        YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
        if args.execute
        else None
    )
    summary = apply_csv_updates(
        rows,
        yt_client,
        execute=args.execute,
        overwrite=args.overwrite,
        backup_dir=args.backup_dir,
    )
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] total=%d updated=%d skipped=%d failed=%d",
        mode,
        summary.total,
        summary.updated,
        summary.skipped,
        summary.failed,
    )
    return 1 if summary.failed > 0 else 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    load_dotenv()
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    handlers = {
        "auth": handle_auth,
        "inventory": handle_inventory,
        "clean": handle_clean,
        "prune-shorts": handle_prune_shorts,
        "batch-update": handle_batch_update,
        "update-playlist": handle_update_playlist,
        "add-to-playlist": handle_add_to_playlist,
        "set-thumbnail": handle_set_thumbnail,
        "make-thumbnails": handle_make_thumbnails,
        "scan": _handle_scan,
        "apply": _handle_apply,
    }
    try:
        handler = handlers.get(args.command)
        return handler(args) if handler is not None else 1
    except YouTubeManagerError as exc:
        logger.error("Aborted: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
