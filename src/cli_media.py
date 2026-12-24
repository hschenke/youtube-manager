"""CLI subcommands for playlist metadata updates and thumbnail uploads."""

import argparse
import logging
from pathlib import Path

from src.backup import DEFAULT_BACKUP_DIR
from src.exceptions import ValidationError
from src.playlist_items import add_videos_to_playlist, load_playlist_video_ids_input
from src.youtube_client import YouTubeClient
from src.youtube_media import (
    ThumbnailJob,
    apply_thumbnail_batch,
    load_thumbnail_batch,
    update_playlist_snippet,
)

logger = logging.getLogger(__name__)


def add_media_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register update-playlist and set-thumbnail subcommands."""
    pl_p = sub.add_parser("update-playlist", help="Update playlist title or description")
    pl_p.add_argument("--playlist", required=True, help="YouTube playlist ID or URL")
    pl_p.add_argument("--title", default=None, help="New playlist title")
    pl_p.add_argument("--description", default=None, help="Replace full playlist description")
    pl_p.add_argument(
        "--append-description", default=None, help="Append text/hashtags if not already present"
    )
    pl_p.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Backup dir")
    pl_p.add_argument("--execute", action="store_true", help="Write changes (default: dry-run)")
    pl_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    pl_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")

    th_p = sub.add_parser("set-thumbnail", help="Upload custom thumbnail(s) to YouTube")
    src_group = th_p.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--video", default=None, help="Single video ID or URL")
    src_group.add_argument("--input", type=Path, default=None, help="JSON or CSV batch file")
    th_p.add_argument("--image", type=Path, default=None, help="Image path (required with --video)")
    th_p.add_argument("--execute", action="store_true", help="Upload live (default: dry-run)")
    th_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    th_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")

    add_p = sub.add_parser(
        "add-to-playlist", help="Add videos to a YouTube playlist (skips duplicates, dry-run)"
    )
    add_p.add_argument(
        "--playlist",
        default=None,
        help="Target playlist ID or URL (overrides playlist_id from --input JSON)",
    )
    add_src = add_p.add_mutually_exclusive_group(required=True)
    add_src.add_argument("--videos", nargs="+", help="One or more video IDs or URLs")
    add_src.add_argument("--input", type=Path, default=None, help="JSON file with video IDs")
    add_p.add_argument("--limit", type=int, default=None, help="Max missing videos to insert")
    add_p.add_argument("--execute", action="store_true", help="Insert live (default: dry-run)")
    add_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    add_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")


def handle_update_playlist(args: argparse.Namespace) -> int:
    """Preview or execute a YouTube playlist snippet update."""
    if args.title is None and args.description is None and args.append_description is None:
        raise ValidationError(
            "Provide at least one of --title, --description, or --append-description."
        )
    if args.description is not None and args.append_description is not None:
        raise ValidationError("Use either --description or --append-description, not both.")
    client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    result = update_playlist_snippet(
        client.get_service(),
        args.playlist,
        title=args.title,
        description=args.description,
        append_description=args.append_description,
        execute=args.execute,
        backup_dir=args.backup_dir,
    )
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info("[%s] update-playlist %s changed=%s", mode, result.playlist_id, result.changed)
    if result.backup_path is not None:
        logger.info("Backup saved: %s", result.backup_path)
    return 0


def handle_set_thumbnail(args: argparse.Namespace) -> int:
    """Preview or upload one or more custom video thumbnails."""
    if args.video is not None:
        if args.image is None:
            raise ValidationError("--image is required when using --video.")
        jobs = [ThumbnailJob(video_id=args.video, image_path=args.image)]
    else:
        jobs = load_thumbnail_batch(args.input)
    service = (
        YouTubeClient(
            client_secrets_path=args.client_secrets, token_path=args.token_file
        ).get_service()
        if args.execute
        else None
    )
    summary = apply_thumbnail_batch(jobs, service, execute=args.execute)
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] set-thumbnail total=%d uploaded=%d skipped=%d failed=%d",
        mode,
        summary.total,
        summary.uploaded,
        summary.skipped,
        summary.failed,
    )
    return 1 if summary.failed > 0 else 0


def handle_add_to_playlist(args: argparse.Namespace) -> int:
    """Preview or insert missing videos into a target YouTube playlist."""
    json_playlist_id: str | None = None
    if args.input is not None:
        json_playlist_id, video_ids = load_playlist_video_ids_input(args.input)
    else:
        video_ids = list(args.videos)
    playlist_id = args.playlist or json_playlist_id
    if not playlist_id:
        raise ValidationError("Provide --playlist or include 'playlist_id' in --input JSON.")
    client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    summary = add_videos_to_playlist(
        client, playlist_id, video_ids, execute=args.execute, limit=args.limit
    )
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] add-to-playlist total=%d added=%d skipped=%d failed=%d",
        mode,
        summary.total,
        summary.updated,
        summary.skipped,
        summary.failed,
    )
    return 1 if summary.failed > 0 else 0
