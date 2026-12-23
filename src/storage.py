"""UTF-8 CSV persistence (without BOM) for scan results."""

import csv
from dataclasses import fields
from pathlib import Path

from src.exceptions import ValidationError
from src.models import ScanRow

CSV_COLUMNS = tuple(f.name for f in fields(ScanRow))


def write_scan_rows(csv_path: Path, rows: list[ScanRow]) -> None:
    """Write scan rows to CSV encoded as UTF-8 without BOM."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "video_id": row.video_id,
                    "url": row.url,
                    "title": row.title,
                    "status": row.status,
                    "artist": row.artist,
                    "track_title": row.track_title,
                    "music_credit": row.music_credit,
                    "sample_offset_sec": row.sample_offset_sec,
                    "has_existing_music": "yes" if row.has_existing_music else "no",
                    "existing_music": row.existing_music,
                    "apply": row.apply,
                    "notes": row.notes,
                }
            )


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"yes", "true", "1"}


def read_scan_rows(csv_path: Path) -> list[ScanRow]:
    """Read and validate scan rows from a review CSV file."""
    if not csv_path.is_file():
        raise ValidationError(f"CSV file not found: {csv_path}")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not set(CSV_COLUMNS).issubset(set(reader.fieldnames)):
            raise ValidationError(f"CSV missing required columns: {CSV_COLUMNS}")
        return [
            ScanRow(
                video_id=(item.get("video_id") or "").strip(),
                url=(item.get("url") or "").strip(),
                title=(item.get("title") or "").strip(),
                status=(item.get("status") or "").strip(),
                artist=(item.get("artist") or "").strip(),
                track_title=(item.get("track_title") or "").strip(),
                music_credit=(item.get("music_credit") or "").strip(),
                sample_offset_sec=(item.get("sample_offset_sec") or "").strip(),
                has_existing_music=_parse_bool(item.get("has_existing_music") or ""),
                existing_music=(item.get("existing_music") or "").strip(),
                apply=(item.get("apply") or "").strip(),
                notes=(item.get("notes") or "").strip(),
            )
            for item in reader
        ]


def load_approved_music_credits(csv_path: Path) -> dict[str, str]:
    """Return {video_id: music_credit} for rows approved with apply=yes."""
    return {
        row.video_id: row.music_credit.strip()
        for row in read_scan_rows(csv_path)
        if row.apply.strip().lower() == "yes" and row.video_id and row.music_credit.strip()
    }
