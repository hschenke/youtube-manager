"""CLI subcommand registration and handler for batch-update."""

import argparse
import logging
from pathlib import Path

from src.backup import DEFAULT_BACKUP_DIR
from src.batch_updater import apply_batch_updates, load_batch_updates
from src.youtube_client import YouTubeClient

logger = logging.getLogger(__name__)


def add_batch_update_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the batch-update subcommand."""
    batch_p = sub.add_parser(
        "batch-update", help="Apply title, description, or tags updates from JSON/CSV"
    )
    batch_p.add_argument(
        "--input", type=Path, required=True, help="Input JSON or CSV file with updates"
    )
    batch_p.add_argument(
        "--show-diffs", type=int, default=5, help="Max unified diffs to preview"
    )
    batch_p.add_argument(
        "--backup-dir",
        type=Path,
        default=DEFAULT_BACKUP_DIR,
        help="Directory for pre-write JSON snippet backups",
    )
    batch_p.add_argument(
        "--execute",
        action="store_true",
        help="Apply live updates to YouTube (default: dry-run)",
    )
    batch_p.add_argument("--client-secrets", type=Path, default=None, help="OAuth client JSON")
    batch_p.add_argument("--token-file", type=Path, default=None, help="OAuth token cache JSON")


def handle_batch_update(args: argparse.Namespace) -> int:
    """Preview or execute batch title/description/tags updates."""
    updates = load_batch_updates(args.input)
    client = YouTubeClient(client_secrets_path=args.client_secrets, token_path=args.token_file)
    summary = apply_batch_updates(
        updates,
        client,
        execute=args.execute,
        backup_dir=args.backup_dir,
        max_diff_preview=args.show_diffs,
    )
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    logger.info(
        "[%s] batch-update total=%d updated=%d skipped=%d failed=%d",
        mode,
        summary.total,
        summary.updated,
        summary.skipped,
        summary.failed,
    )
    return 1 if summary.failed > 0 else 0
