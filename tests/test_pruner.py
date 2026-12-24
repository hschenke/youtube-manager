"""Unit tests for official Shorts verification, pruning logic, and prune-shorts CLI."""

import json
from pathlib import Path
from typing import Any

import pytest
from src import cli, cli_prune
from src.exceptions import ValidationError, YouTubeApiError
from src.inventory import load_inventory_channel_id, write_inventory_json
from src.models import ChannelInfo, ChannelVideo
from src.pruner import execute_prune, find_low_view_shorts, hydrate_missing_shorts
from src.validators import build_channel_shorts_url, parse_channel_id


def _video(
    video_id: str, views: int, *, privacy: str = "public", duration: int = 20, pub: str = "2025-01"
) -> ChannelVideo:
    return ChannelVideo(
        video_id=video_id,
        title=f"Title {video_id}",
        description="Desc",
        published_at=f"{pub}-01T00:00:00Z",
        privacy_status=privacy,
        category_id="22",
        tags=(),
        duration_sec=duration,
        view_count=views,
        like_count=0,
        comment_count=0,
        is_short_candidate=duration <= 60,
    )


def test_parse_channel_id_and_shorts_url() -> None:
    cid = "UCDhClHKY5pdGsnnxbSD1JtA"
    assert parse_channel_id(cid) == cid
    assert build_channel_shorts_url(cid) == f"https://www.youtube.com/channel/{cid}/shorts"
    with pytest.raises(ValidationError):
        parse_channel_id("not-a-channel-id")


def test_find_low_view_shorts_strict_membership_and_dedup() -> None:
    videos = [
        _video("short_low_1", 50, pub="2025-02"),
        _video("short_low_1", 50, pub="2025-02"),  # duplicate entry
        _video("short_low_2", 10, pub="2025-03"),
        _video("short_high_", 150),
        _video("video_16x9_", 5),  # <= 60s but NOT in official short_ids
        _video("short_priv_", 5, privacy="unlisted"),
    ]
    short_ids = {"short_low_1", "short_low_2", "short_high_", "short_priv_"}
    targets = find_low_view_shorts(videos, short_ids, max_views=99, privacy="public")
    assert [v.video_id for v in targets] == ["short_low_2", "short_low_1"]

    with pytest.raises(ValidationError):
        find_low_view_shorts(videos, short_ids, max_views=-1)


def test_execute_prune_dry_run_backup_and_isolation(tmp_path: Path) -> None:
    targets = [_video("short_ok_01", 10), _video("short_err_2", 20)]
    dry = execute_prune(targets, None, execute=False, backup_dir=tmp_path)
    assert dry.updated == 2
    assert dry.failed == 0
    assert list(tmp_path.glob("*_prune_delete.json")) == []

    class _FakeClient:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def get_video_snippet(self, video_id: str) -> dict[str, Any]:
            if video_id == "short_err_2":
                raise YouTubeApiError("Simulated read error")
            return {"title": f"T-{video_id}", "description": "Original"}

        def delete_video(self, video_id: str) -> None:
            self.deleted.append(video_id)

    fake = _FakeClient()
    live = execute_prune(targets, fake, execute=True, backup_dir=tmp_path)
    assert live.updated == 1
    assert live.failed == 1
    assert fake.deleted == ["short_ok_01"]

    backups = list(tmp_path.glob("*_prune_delete.json"))
    assert len(backups) == 1
    payload = json.loads(backups[0].read_text(encoding="utf-8"))
    assert payload["action"] == "prune_delete"
    assert payload["count"] == 1
    assert payload["items"][0]["video_id"] == "short_ok_01"


def test_cli_prune_shorts_from_inventory_dry_run(tmp_path: Path, monkeypatch) -> None:
    channel = ChannelInfo("UCDhClHKY5pdGsnnxbSD1JtA", "Coastal", "@coastal", "UU123", 2)
    videos = [_video("short_low_1", 12), _video("video_16x9_", 3)]
    inv_path = tmp_path / "inv.json"
    write_inventory_json(inv_path, channel, videos)
    assert load_inventory_channel_id(inv_path) == "UCDhClHKY5pdGsnnxbSD1JtA"

    monkeypatch.setattr(cli_prune, "fetch_official_short_ids", lambda cid: {"short_low_1"})
    exit_code = cli.main(["prune-shorts", "--from-inventory", str(inv_path), "--max-views", "99"])
    assert exit_code == 0


def test_hydrate_missing_shorts_behavior() -> None:
    existing = _video("short_a", 50)

    class _NoCallClient:
        def get_videos_batch(self, video_ids: list[str]) -> list[dict[str, Any]]:
            raise AssertionError("Should not be called when no IDs are missing")

    assert hydrate_missing_shorts([existing], {"short_a"}, _NoCallClient()) == [existing]

    assert hydrate_missing_shorts([existing], {"short_a", "short_miss"}, None) == [existing]

    class _HydrateClient:
        def __init__(self) -> None:
            self.requested: list[str] = []

        def get_videos_batch(self, video_ids: list[str]) -> list[dict[str, Any]]:
            self.requested.extend(video_ids)
            return [
                {
                    "id": "short_miss",
                    "snippet": {
                        "title": "Missing Short",
                        "description": "",
                        "publishedAt": "2025-02-01T00:00:00Z",
                        "categoryId": "22",
                    },
                    "contentDetails": {"duration": "PT16S"},
                    "status": {"privacyStatus": "public"},
                    "statistics": {"viewCount": "12"},
                }
            ]

    client = _HydrateClient()
    hydrated = hydrate_missing_shorts([existing], {"short_a", "short_miss"}, client)
    assert client.requested == ["short_miss"]
    assert [v.video_id for v in hydrated] == ["short_a", "short_miss"]
    targets = find_low_view_shorts(hydrated, {"short_a", "short_miss"}, max_views=99)
    assert [v.video_id for v in targets] == ["short_miss", "short_a"]
