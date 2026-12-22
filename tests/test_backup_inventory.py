"""Unit tests for backup, quota estimation, diff, and inventory helpers."""

import csv
import json
from pathlib import Path

import pytest
from src.backup import create_snippet_backup, estimate_quota, format_unified_diff
from src.exceptions import ValidationError
from src.inventory import (
    filter_videos,
    parse_channel_video,
    parse_iso8601_duration,
    write_inventory_csv,
    write_inventory_json,
)
from src.models import ChannelInfo


def _sample_api_item(
    video_id: str,
    *,
    duration: str = "PT45S",
    privacy: str = "public",
    views: int = 80,
) -> dict[str, object]:
    return {
        "id": video_id,
        "snippet": {
            "title": f"Video {video_id}",
            "description": "Drone view",
            "publishedAt": "2026-01-01T00:00:00Z",
            "categoryId": "22",
            "tags": ["drone", "4k"],
            "defaultLanguage": "en",
        },
        "contentDetails": {"duration": duration},
        "status": {"privacyStatus": privacy},
        "statistics": {"viewCount": str(views), "likeCount": "5", "commentCount": "1"},
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("PT45S", 45),
        ("PT1M30S", 90),
        ("PT1H2M3S", 3723),
        ("P1DT1M", 86460),
        (None, None),
        ("", None),
        ("INVALID", None),
        ("PT", None),
    ],
)
def test_parse_iso8601_duration(raw: str | None, expected: int | None) -> None:
    assert parse_iso8601_duration(raw) == expected


def test_parse_and_filter_videos() -> None:
    videos = [
        parse_channel_video(_sample_api_item("aaaaaaaaaaa", duration="PT45S", views=50)),
        parse_channel_video(
            _sample_api_item("bbbbbbbbbbb", duration="PT3M10S", privacy="unlisted", views=250)
        ),
        parse_channel_video(
            _sample_api_item("ccccccccccc", duration="PT60S", privacy="private", views=10)
        ),
    ]
    assert videos[0].is_short_candidate is True
    assert videos[1].is_short_candidate is False
    assert videos[2].is_short_candidate is True
    assert videos[0].url == "https://www.youtube.com/watch?v=aaaaaaaaaaa"

    assert [v.video_id for v in filter_videos(videos, privacy="public")] == ["aaaaaaaaaaa"]
    assert [v.video_id for v in filter_videos(videos, shorts_only=True)] == [
        "aaaaaaaaaaa",
        "ccccccccccc",
    ]
    assert [v.video_id for v in filter_videos(videos, max_views=99)] == [
        "aaaaaaaaaaa",
        "ccccccccccc",
    ]
    with pytest.raises(ValidationError):
        filter_videos(videos, privacy="friends")


def test_write_inventory_json_and_csv_no_bom(tmp_path: Path) -> None:
    channel = ChannelInfo(
        channel_id="UCDhClHKY5pdGsnnxbSD1JtA",
        title="Coastal Cinema",
        custom_url="@coastalcinema",
        uploads_playlist_id="UUDhClHKY5pdGsnnxbSD1JtA",
        video_count=1,
    )
    videos = [parse_channel_video(_sample_api_item("aaaaaaaaaaa"))]
    json_path = tmp_path / "inventory.json"
    csv_path = tmp_path / "inventory.csv"

    write_inventory_json(json_path, channel, videos)
    write_inventory_csv(csv_path, videos)

    raw_json = json_path.read_bytes()
    raw_csv = csv_path.read_bytes()
    assert not raw_json.startswith(b"\xef\xbb\xbf")
    assert not raw_csv.startswith(b"\xef\xbb\xbf")

    payload = json.loads(raw_json.decode("utf-8"))
    assert payload["count"] == 1
    assert payload["channel"]["channel_id"] == "UCDhClHKY5pdGsnnxbSD1JtA"
    assert payload["videos"][0]["tags"] == ["drone", "4k"]

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["video_id"] == "aaaaaaaaaaa"
    assert rows[0]["is_short_candidate"] == "yes"
    assert rows[0]["tags"] == "drone | 4k"


def test_estimate_quota() -> None:
    ok = estimate_quota("videos.update", 115)
    assert ok.total_units == 5750
    assert ok.fits_daily_quota is True

    over = estimate_quota("videos.update", 250)
    assert over.total_units == 12500
    assert over.fits_daily_quota is False

    with pytest.raises(ValidationError):
        estimate_quota("videos.update", -1)
    with pytest.raises(ValidationError):
        estimate_quota("unknown.op", 1)


def test_create_snippet_backup_and_traversal_guard(tmp_path: Path) -> None:
    saved = create_snippet_backup(
        [{"video_id": "aaaaaaaaaaa", "snippet": {"title": "Test"}}],
        action="apply",
        backup_dir=tmp_path,
    )
    raw = saved.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    data = json.loads(raw.decode("utf-8"))
    assert data["action"] == "apply"
    assert data["count"] == 1

    with pytest.raises(ValidationError):
        create_snippet_backup([], action="../evil", backup_dir=tmp_path)


def test_format_unified_diff() -> None:
    diff = format_unified_diff("old line\nsame", "new line\nsame", label="desc")
    assert "-old line" in diff
    assert "+new line" in diff
    assert "desc (before)" in diff
