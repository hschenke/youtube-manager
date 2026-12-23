"""CLI subcommand registrations and handlers for auth and inventory."""

import argparse
import logging
from datetime import UTC, datetime
from pathlib import Path

from src.backup import DEFAULT_BACKUP_DIR
from src.cleaner import apply_clean_changes, plan_clean_changes
from src.inventory import (
    filter_videos,
    load_inventory_json,
    write_inventory_csv,
    write_inventory_json,
)
from src.storage import load_approved_music_credits
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def _add_oauth_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    parser.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")


def add_auth_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the auth subcommand."""
    auth_p = sub.add_parser("auth", help="Check OAuth status or authorize YouTube Data API")
    auth_p.add_argument(
        "--status", action="store_true", help="Inspect local OAuth files without opening browser"
    )
    auth_p.add_argument(
        "--reauth", action="store_true", help="Force a new interactive OAuth browser login"
    )
    _add_oauth_args(auth_p)


def handle_auth(args: argparse.Namespace) -> int:
    """Handle auth --status and interactive OAuth verification."""
    client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    if args.status:
        status = client.get_auth_status()
        logger.info(
            "OAuth status: client_secrets=%s (exists=%s), token=%s "
            "(exists=%s, valid=%s, expired=%s, refresh_token=%s)",
            status.client_secrets_path,
            status.client_secrets_exists,
            status.token_path,
            status.token_exists,
            status.token_valid,
            status.token_expired,
            status.has_refresh_token,
        )
        ready = status.client_secrets_exists or status.token_valid or status.has_refresh_token
        return 0 if ready else 1
    channel = client.authenticate(force_reauth=args.reauth)
    logger.info(
        "Authenticated channel: title='%s' id=%s handle=%s uploads=%s videos=%d",
        channel.title,
        channel.channel_id,
        channel.custom_url or "none",
        channel.uploads_playlist_id,
        channel.video_count,
    )
    return 0


def add_inventory_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the inventory subcommand."""
    inv_p = sub.add_parser("inventory", help="Export full channel inventory via YouTube Data API")
    inv_p.add_argument("--limit", type=int, default=None, help="Optional max number of videos")
    inv_p.add_argument(
        "--privacy",
        choices=("all", "public", "unlisted", "private"),
        default="all",
        help="Filter exported videos by privacy status",
    )
    inv_p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output JSON path (default: backups/inventory_<timestamp>.json)",
    )
    inv_p.add_argument("--csv", type=Path, default=None, help="Optional output CSV path")
    _add_oauth_args(inv_p)


def handle_inventory(args: argparse.Namespace) -> int:
    """Fetch channel inventory via API and export JSON (and optional CSV)."""
    client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    channel, videos = client.list_channel_videos(limit=args.limit)
    filtered = filter_videos(videos, privacy=args.privacy)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    json_path = args.output or (DEFAULT_BACKUP_DIR / f"inventory_{timestamp}.json")
    saved_json = write_inventory_json(json_path, channel, filtered)
    public_count = sum(1 for v in filtered if v.privacy_status == "public")
    unlisted_count = sum(1 for v in filtered if v.privacy_status == "unlisted")
    private_count = sum(1 for v in filtered if v.privacy_status == "private")
    short_count = sum(1 for v in filtered if v.is_short_candidate)
    logger.info(
        "Inventory exported: total=%d public=%d unlisted=%d private=%d short_candidates=%d -> %s",
        len(filtered),
        public_count,
        unlisted_count,
        private_count,
        short_count,
        saved_json,
    )
    if args.csv is not None:
        saved_csv = write_inventory_csv(args.csv, filtered)
        logger.info("Inventory CSV exported: %s", saved_csv)
    return 0


def add_clean_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the clean subcommand for branding or regex batch cleanup."""
    clean_p = sub.add_parser("clean", help="Clean titles/descriptions with dry-run diff and backup")
    clean_p.add_argument(
        "--from-inventory", type=Path, default=None, help="Load videos from local inventory JSON"
    )
    clean_p.add_argument(
        "--privacy",
        choices=("all", "public", "unlisted", "private"),
        default="public",
        help="Filter videos by privacy status (default: public)",
    )
    clean_p.add_argument(
        "--field",
        choices=("description", "title", "both"),
        default="description",
        help="Which field(s) to clean",
    )
    rule_group = clean_p.add_mutually_exclusive_group(required=True)
    rule_group.add_argument(
        "--preset", choices=("branding",), help="Remove legacy handles/Holgi (keeps Holli)"
    )
    rule_group.add_argument("--pattern", help="Custom regex pattern to replace")
    clean_p.add_argument("--replacement", default="", help="Replacement string for --pattern")
    clean_p.add_argument(
        "--case-sensitive", action="store_true", help="Match --pattern case-sensitively"
    )
    clean_p.add_argument(
        "--normalize-music",
        action="store_true",
        help="Also normalize existing Music: headers to '🎵 Music: Artist - Title'",
    )
    clean_p.add_argument(
        "--music-csv",
        type=Path,
        default=None,
        help="Optional reviewed scan CSV to inject '🎵 Music:' credits in the same update",
    )
    clean_p.add_argument("--limit", type=int, default=None, help="Max planned updates to process")
    clean_p.add_argument("--show-diffs", type=int, default=5, help="Max unified diffs to preview")
    clean_p.add_argument(
        "--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Pre-write JSON backup dir"
    )
    clean_p.add_argument(
        "--execute", action="store_true", help="Apply live updates to YouTube (default: dry-run)"
    )
    _add_oauth_args(clean_p)


def handle_clean(args: argparse.Namespace) -> int:
    """Preview or execute branding/regex cleanup across channel videos."""
    client: YouTubeClient | None = None
    if args.from_inventory is not None:
        videos = load_inventory_json(args.from_inventory)
    else:
        client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
        _, videos = client.list_channel_videos()
    filtered = filter_videos(videos, privacy=args.privacy)
    music_credits = load_approved_music_credits(args.music_csv) if args.music_csv else None
    changes = plan_clean_changes(
        filtered,
        field=args.field,
        preset=args.preset,
        pattern=args.pattern,
        replacement=args.replacement,
        ignore_case=not args.case_sensitive,
        normalize_music=args.normalize_music,
        music_credits=music_credits,
    )
    if args.limit is not None and args.limit >= 0:
        changes = changes[: args.limit]
    if args.execute and client is None:
        client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    summary = apply_clean_changes(
        changes,
        client,
        execute=args.execute,
        backup_dir=args.backup_dir,
        max_diff_preview=args.show_diffs,
    )
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] clean total=%d updated=%d skipped=%d failed=%d",
        mode, summary.total, summary.updated, summary.skipped, summary.failed,
    )
    return 1 if summary.failed > 0 else 0
