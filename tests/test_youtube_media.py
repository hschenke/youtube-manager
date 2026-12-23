"""Unit tests for playlist snippet updates and thumbnail upload helpers."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from src.exceptions import ValidationError
from src.youtube_media import (
    MAX_THUMBNAIL_BYTES,
    ThumbnailJob,
    apply_thumbnail_batch,
    load_thumbnail_batch,
    set_video_thumbnail,
    update_playlist_snippet,
    validate_thumbnail_file,
)


def _mock_playlist_service(title: str, description: str, lang: str = "en") -> MagicMock:
    service = MagicMock()
    service.playlists.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ",
                "snippet": {"title": title, "description": description, "defaultLanguage": lang},
            }
        ]
    }
    service.playlists.return_value.update.return_value.execute.return_value = {}
    return service


def test_update_playlist_dry_run_skips_write(tmp_path: Path) -> None:
    svc = _mock_playlist_service("Roadtrip", "Best coastal drives")
    result = update_playlist_snippet(
        svc,
        "PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ",
        append_description="#4KDrone #Roadtrip",
        execute=False,
        backup_dir=tmp_path,
    )
    assert result.changed is True
    assert result.after_description == "Best coastal drives\n\n#4KDrone #Roadtrip"
    assert result.backup_path is None
    svc.playlists.return_value.update.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_update_playlist_execute_creates_backup_and_updates(tmp_path: Path) -> None:
    svc = _mock_playlist_service("Roadtrip", "Best coastal drives")
    result = update_playlist_snippet(
        svc,
        "PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ",
        append_description="#4KDrone #Roadtrip",
        execute=True,
        backup_dir=tmp_path,
    )
    assert result.changed is True
    assert result.backup_path is not None and result.backup_path.is_file()
    backup_data = json.loads(result.backup_path.read_text(encoding="utf-8"))
    assert backup_data["items"][0]["snippet"]["description"] == "Best coastal drives"
    svc.playlists.return_value.update.assert_called_once()
    call_body: dict[str, Any] = svc.playlists.return_value.update.call_args.kwargs["body"]
    assert call_body["snippet"]["description"] == "Best coastal drives\n\n#4KDrone #Roadtrip"
    assert call_body["snippet"]["defaultLanguage"] == "en"


def test_update_playlist_append_idempotent(tmp_path: Path) -> None:
    svc = _mock_playlist_service("Roadtrip", "Best drives\n\n#4KDrone #Roadtrip")
    result = update_playlist_snippet(
        svc,
        "PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ",
        append_description="#4KDrone #Roadtrip",
        execute=True,
        backup_dir=tmp_path,
    )
    assert result.changed is False
    assert result.backup_path is None
    svc.playlists.return_value.update.assert_not_called()


def test_validate_thumbnail_file_rules(tmp_path: Path) -> None:
    png = tmp_path / "ok.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    assert validate_thumbnail_file(png) == "image/png"

    jpg = tmp_path / "ok.JPG"
    jpg.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 32)
    assert validate_thumbnail_file(jpg) == "image/jpeg"

    with pytest.raises(ValidationError, match="does not exist"):
        validate_thumbnail_file(tmp_path / "missing.png")

    bad_ext = tmp_path / "bad.webp"
    bad_ext.write_bytes(b"data")
    with pytest.raises(ValidationError, match="Unsupported thumbnail format"):
        validate_thumbnail_file(bad_ext)

    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(ValidationError, match="empty"):
        validate_thumbnail_file(empty)

    huge = tmp_path / "huge.png"
    huge.write_bytes(b"x" * (MAX_THUMBNAIL_BYTES + 1))
    with pytest.raises(ValidationError, match="2 MB"):
        validate_thumbnail_file(huge)


def test_set_thumbnail_and_batch_loader(tmp_path: Path) -> None:
    img = tmp_path / "thumb.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 16)
    csv_file = tmp_path / "jobs.csv"
    csv_file.write_text(f"video_id,image_path\nE_oKv4gPBiw,{img}\n", encoding="utf-8")
    jobs = load_thumbnail_batch(csv_file)
    assert len(jobs) == 1
    assert jobs[0] == ThumbnailJob(video_id="E_oKv4gPBiw", image_path=img)

    json_file = tmp_path / "jobs.json"
    json_file.write_text(
        json.dumps([{"video_id": "E_oKv4gPBiw", "image_path": str(img)}]),
        encoding="utf-8",
    )
    assert load_thumbnail_batch(json_file) == jobs

    dry_summary = apply_thumbnail_batch(jobs, None, execute=False)
    assert dry_summary.uploaded == 1 and dry_summary.failed == 0

    svc = MagicMock()
    svc.thumbnails.return_value.set.return_value.execute.return_value = {}
    with patch("src.youtube_media.MediaFileUpload") as mock_upload:
        mock_upload.return_value = object()
        assert set_video_thumbnail(svc, "E_oKv4gPBiw", img, execute=True) is True
    svc.thumbnails.return_value.set.assert_called_once()
