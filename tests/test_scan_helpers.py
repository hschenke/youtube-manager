"""Unit tests for inventory-backed scan helpers and checkpoint fast-path."""

import json
from pathlib import Path

from src import pipeline
from src.models import ScanRow, TrackMatch, VideoItem
from src.scan_helpers import load_resumable_rows, merge_scan_rows, video_items_from_inventory
from src.storage import write_scan_rows


def _write_inventory(path: Path) -> None:
    payload = {
        "channel": {"channel_id": "UCDhClHKY5pdGsnnxbSD1JtA"},
        "videos": [
            {
                "video_id": "vidMissing1",
                "title": "Missing 1",
                "description": "No music yet",
                "published_at": "2026-01-01T00:00:00Z",
                "privacy_status": "public",
                "category_id": "22",
                "tags": [],
                "duration_sec": 120,
                "view_count": 50,
                "like_count": 1,
                "comment_count": 0,
            },
            {
                "video_id": "vidHasMusic",
                "title": "Already Tagged",
                "description": "🎵 Music: Artist - Song\n#drone",
                "published_at": "2026-01-01T00:00:00Z",
                "privacy_status": "public",
                "category_id": "22",
                "tags": [],
                "duration_sec": 90,
                "view_count": 50,
                "like_count": 1,
                "comment_count": 0,
            },
            {
                "video_id": "vidUnlisted",
                "title": "Unlisted Video",
                "description": "No music",
                "published_at": "2026-01-01T00:00:00Z",
                "privacy_status": "unlisted",
                "category_id": "22",
                "tags": [],
                "duration_sec": 60,
                "view_count": 10,
                "like_count": 0,
                "comment_count": 0,
            },
            {
                "video_id": "vidMissing2",
                "title": "Missing 2",
                "description": "🎵 Music: [Track Name / Original Instrumental]",
                "published_at": "2026-01-01T00:00:00Z",
                "privacy_status": "public",
                "category_id": "22",
                "tags": [],
                "duration_sec": 45,
                "view_count": 30,
                "like_count": 0,
                "comment_count": 0,
            },
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _row(video_id: str, status: str) -> ScanRow:
    return ScanRow(
        video_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=video_id,
        status=status,
        artist="A" if status == "matched" else "",
        track_title="B" if status == "matched" else "",
        music_credit="A - B" if status == "matched" else "",
        sample_offset_sec="30" if status == "matched" else "",
        has_existing_music=False,
        existing_music="",
        apply="yes" if status == "matched" else "no",
        notes="",
    )


def test_video_items_from_inventory_filters_and_limits(tmp_path: Path) -> None:
    inv = tmp_path / "inv.json"
    _write_inventory(inv)
    ids, items = video_items_from_inventory(inv, privacy="public", only_missing_music=True)
    assert ids == ["vidMissing1", "vidMissing2"]
    assert items["vidMissing1"].duration_sec == 120.0

    limited_ids, _ = video_items_from_inventory(
        inv, privacy="public", only_missing_music=True, limit=1
    )
    assert limited_ids == ["vidMissing1"]

    long_ids, _ = video_items_from_inventory(
        inv, privacy="public", only_missing_music=True, min_duration_sec=61
    )
    assert long_ids == ["vidMissing1"]


def test_load_resumable_rows_retries_errors(tmp_path: Path) -> None:
    csv_path = tmp_path / "scan.csv"
    write_scan_rows(
        csv_path,
        [_row("vidOk1", "matched"), _row("vidNone", "no_match"), _row("vidErr", "error")],
    )
    by_id, completed = load_resumable_rows(csv_path)
    assert completed == {"vidOk1", "vidNone"}
    merged = merge_scan_rows(by_id, [_row("vidErr", "matched")])
    assert {r.video_id: r.status for r in merged}["vidErr"] == "matched"


def test_scan_youtube_videos_preloaded_and_checkpoint(tmp_path: Path, monkeypatch) -> None:
    def _fail_fetch(*args, **kwargs):
        raise AssertionError("fetch_video_metadata must not be called when preloaded")

    async def _fake_recognize(audio_path, duration_sec, work_dir, delay_sec):
        return TrackMatch(artist="Artist", title="Track", offset_sec=30)

    class _FakeRecognizer:
        recognize_audio_file = staticmethod(_fake_recognize)

    monkeypatch.setattr(pipeline, "fetch_video_metadata", _fail_fetch)
    monkeypatch.setattr(
        pipeline,
        "download_audio",
        lambda vid, wd, *a, **kw: (wd / f"{vid}.m4a"),
    )
    preloaded = {
        "vidMissing1": VideoItem("vidMissing1", "Title 1", "https://youtu.be/1", "", 100.0),
    }
    checkpoints: list[int] = []
    rows = pipeline.scan_youtube_videos(
        ["vidMissing1"],
        _FakeRecognizer(),
        delay_sec=0.0,
        preloaded_items=preloaded,
        on_checkpoint=lambda partial: checkpoints.append(len(partial)),
    )
    assert len(rows) == 1
    assert rows[0].status == "matched"
    assert checkpoints == [1]
