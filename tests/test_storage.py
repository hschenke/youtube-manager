"""Unit tests for UTF-8 CSV persistence."""

from pathlib import Path

import pytest
from src.exceptions import ValidationError
from src.models import ScanRow
from src.storage import read_scan_rows, write_scan_rows


def test_csv_roundtrip_without_bom(tmp_path: Path) -> None:
    csv_path = tmp_path / "matches.csv"
    rows = [
        ScanRow(
            video_id="1ZKQDTvFBZ4",
            url="https://www.youtube.com/watch?v=1ZKQDTvFBZ4",
            title="Port Bolivar",
            status="matched",
            artist="Röyksopp",
            track_title="Eple",
            music_credit="Röyksopp - Eple",
            sample_offset_sec="43",
            has_existing_music=False,
            existing_music="",
            apply="yes",
            notes="Matched via Shazam",
        )
    ]
    write_scan_rows(csv_path, rows)
    raw_bytes = csv_path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")

    loaded = read_scan_rows(csv_path)
    assert loaded == rows


def test_read_scan_rows_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        read_scan_rows(tmp_path / "missing.csv")
