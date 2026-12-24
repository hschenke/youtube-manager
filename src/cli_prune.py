"""CLI subcommand registration and handler for prune-shorts."""

import argparse
import logging
from pathlib import Path

from src.backup import DEFAULT_BACKUP_DIR
from src.exceptions import ValidationError
from src.inventory import load_inventory_channel_id, load_inventory_json
from src.pruner import (
    execute_prune,
    fetch_official_short_ids,
    find_low_view_shorts,
    hydrate_missing_shorts,
)
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def add_prune_shorts_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the prune-shorts subcommand."""
    prune_p = sub.add_parser(
        "prune-shorts",
        help="Delete verified YouTube Shorts below a view threshold (dry-run by default)",
    )
    prune_p.add_argument(
        "--from-inventory", type=Path, default=None, help="Load videos from local inventory JSON"
    )
    prune_p.add_argument(
        "--channel-id",
        default=None,
        help="YouTube channel ID (auto-detected from inventory JSON or authenticated channel)",
    )
    prune_p.add_argument(
        "--max-views", type=int, default=99, help="Max view count to include (default: 99, < 100)"
    )
    prune_p.add_argument(
        "--privacy",
        choices=("all", "public", "unlisted", "private"),
        default="public",
        help="Filter videos by privacy status (default: public)",
    )
    prune_p.add_argument("--limit", type=int, default=None, help="Max Shorts to delete")
    prune_p.add_argument(
        "--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Pre-delete JSON backup dir"
    )
    prune_p.add_argument(
        "--execute",
        action="store_true",
        help="Permanently delete matching Shorts on YouTube (default: dry-run)",
    )
    prune_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    prune_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")


def handle_prune_shorts(args: argparse.Namespace) -> int:
    """Verify official Shorts and preview or execute permanent deletions."""
    client: YouTubeClient | None = None
    channel_id: str | None = args.channel_id
    if args.from_inventory is not None:
        videos = load_inventory_json(args.from_inventory)
        channel_id = channel_id or load_inventory_channel_id(args.from_inventory)
    else:
        client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
        channel, videos = client.list_channel_videos()
        channel_id = channel_id or channel.channel_id
    if not channel_id:
        raise ValidationError("Could not determine channel ID. Pass --channel-id explicitly.")
    short_ids = fetch_official_short_ids(channel_id)
    if args.execute and client is None:
        client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    videos = hydrate_missing_shorts(videos, short_ids, client)
    targets = find_low_view_shorts(
        videos, short_ids, max_views=args.max_views, privacy=args.privacy
    )
    if args.limit is not None and args.limit >= 0:
        targets = targets[: args.limit]
    summary = execute_prune(targets, client, execute=args.execute, backup_dir=args.backup_dir)
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] prune-shorts total=%d deleted=%d skipped=%d failed=%d",
        mode, summary.total, summary.updated, summary.skipped, summary.failed,
    )
    return 1 if summary.failed > 0 else 0
