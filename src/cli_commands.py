"""CLI subcommand registrations and handlers for auth and inventory."""

import argparse
import logging
from datetime import UTC, datetime
from pathlib import Path

from src.backup import DEFAULT_BACKUP_DIR
from src.inventory import filter_videos, write_inventory_csv, write_inventory_json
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
