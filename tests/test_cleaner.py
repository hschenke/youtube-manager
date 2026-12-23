"""Unit tests for branding/regex cleanup, inventory reload, and clean CLI."""

import json
from pathlib import Path
from typing import Any

import pytest
from src import cli
from src.cleaner import (
    apply_clean_changes,
    clean_branding_description,
    clean_branding_title,
    clean_text_regex,
    plan_clean_changes,
)
from src.exceptions import ValidationError, YouTubeApiError
from src.inventory import load_inventory_json, write_inventory_json
from src.models import ChannelInfo, ChannelVideo


def _make_video(
    video_id: str, title: str, description: str, privacy: str = "public"
) -> ChannelVideo:
    return ChannelVideo(
        video_id=video_id,
        title=title,
        description=description,
        published_at="2026-01-01T00:00:00Z",
        privacy_status=privacy,
        category_id="22",
        tags=("drone",),
        duration_sec=30,
        view_count=100,
        like_count=5,
        comment_count=1,
        is_short_candidate=True,
    )


def test_clean_branding_description_preserves_holli_and_content() -> None:
    raw = (
        "Beautiful bay!\n\n"
        "Music:\nArtist - Track\n"
        "Maps: https://maps.google.com/?q=1,2\n"
        "@holgithegreat\n"
        "#holgithegreat\n"
        "\u200e\u2068@holgithegreat\u2069\n"
        "All: https://youtube.com/@holgithegreat\n"
        "Filmed by Holgi with Holli\n"
        "Follow @holgisnet for updates\n"
        "#drone #beach\n"
    )
    cleaned = clean_branding_description(raw)
    assert "holgithegreat" not in cleaned.lower()
    assert "holgisnet" not in cleaned.lower()
    assert "holgi" not in cleaned.lower()
    assert "Holli" in cleaned
    assert "Music:\nArtist - Track" in cleaned
    assert "Maps: https://maps.google.com/?q=1,2" in cleaned
    assert "#drone #beach" in cleaned


def test_clean_branding_title_cases() -> None:
    raw_title = "Drone over Froggies Beach - more \u200e\u2068@holgithegreat\u2069\xa0"
    assert clean_branding_title(raw_title) == "Drone over Froggies Beach"
    assert (
        clean_branding_title("#drone #travelhttps://youtube.com/@holgithegreat #sydney")
        == "#drone #travel #sydney"
    )
    assert (
        clean_branding_title("Holli sunset #drone https://youtube.com/@holgithegreat")
        == "Holli sunset #drone"
    )
    assert clean_branding_title("Holli Beach 4K") == "Holli Beach 4K"


def test_clean_text_regex_and_invalid_pattern() -> None:
    assert clean_text_regex("Old line\nKeep me\nfoo bar", r"old line") == "Keep me\nfoo bar"
    assert clean_text_regex("Hello World", r"World", "Ocean") == "Hello Ocean"
    with pytest.raises(ValidationError):
        clean_text_regex("abc", r"[unclosed")


def test_load_inventory_json_roundtrip(tmp_path: Path) -> None:
    channel = ChannelInfo("UC123", "Coastal", "@coastal", "UU123", 1)
    original = [_make_video("vid00000001", "Title", "Desc @holgithegreat")]
    inv_path = tmp_path / "inventory.json"
    write_inventory_json(inv_path, channel, original)
    loaded = load_inventory_json(inv_path)
    assert loaded == original

    with pytest.raises(ValidationError):
        load_inventory_json(tmp_path / "missing.json")


def test_apply_clean_changes_dry_run_execute_backup_and_isolation(tmp_path: Path) -> None:
    videos = [
        _make_video("vid00000001", "Good Title", "Desc\n@holgithegreat"),
        _make_video("vid00000002", "Bad - more @holgithegreat", "Keep Holli"),
        _make_video("vid00000003", "Clean Title", "No legacy handle"),
    ]
    changes = plan_clean_changes(videos, field="both", preset="branding")
    assert [c.video_id for c in changes] == ["vid00000001", "vid00000002"]

    dry = apply_clean_changes(changes, None, execute=False, backup_dir=tmp_path)
    assert dry.updated == 2
    assert dry.failed == 0
    assert list(tmp_path.glob("*_clean.json")) == []

    class _FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str | None, str | None]] = []

        def get_video_snippet(self, video_id: str) -> dict[str, Any]:
            if video_id == "vid00000002":
                raise YouTubeApiError("Simulated read error")
            return {"title": "Good Title", "description": "Desc\n@holgithegreat"}

        def update_video_snippet(
            self,
            video_id: str,
            *,
            title: str | None = None,
            description: str | None = None,
            tags: list[str] | None = None,
        ) -> dict[str, Any]:
            self.calls.append((video_id, title, description))
            return {}

    fake = _FakeClient()
    live = apply_clean_changes(changes, fake, execute=True, backup_dir=tmp_path)
    assert live.updated == 1
    assert live.failed == 1
    assert fake.calls == [("vid00000001", None, "Desc")]

    backups = list(tmp_path.glob("*_clean.json"))
    assert len(backups) == 1
    payload = json.loads(backups[0].read_text(encoding="utf-8"))
    assert payload["action"] == "clean"
    assert payload["count"] == 1
    assert payload["items"][0]["video_id"] == "vid00000001"


def test_cli_clean_from_inventory_dry_run(tmp_path: Path) -> None:
    channel = ChannelInfo("UC123", "Coastal", "@coastal", "UU123", 1)
    videos = [_make_video("vid00000001", "Sunset", "Hello\n@holgithegreat")]
    inv_path = tmp_path / "inv.json"
    write_inventory_json(inv_path, channel, videos)
    exit_code = cli.main(
        [
            "clean",
            "--from-inventory",
            str(inv_path),
            "--privacy",
            "public",
            "--field",
            "description",
            "--preset",
            "branding",
        ]
    )
    assert exit_code == 0


def test_plan_clean_changes_combines_branding_and_normalize_music() -> None:
    videos = [
        _make_video(
            "vid00000001",
            "Coastal Flight",
            "With Holli\n\nMusic:\nArtist - Track\n\n#drone\n\n@holgithegreat",
        )
    ]
    changes = plan_clean_changes(
        videos, field="description", preset="branding", normalize_music=True
    )
    assert len(changes) == 1
    new_desc = changes[0].new_description
    assert "With Holli" in new_desc
    assert "🎵 Music: Artist - Track" in new_desc
    assert "@holgithegreat" not in new_desc
    assert "#drone" in new_desc


def test_plan_clean_changes_injects_music_csv_credit_in_same_update() -> None:
    videos = [
        _make_video(
            "vid00000001",
            "Coastal Flight",
            "With Holli\n\nMusic:\n\n#drone\n\n@holgithegreat",
        )
    ]
    changes = plan_clean_changes(
        videos,
        field="description",
        preset="branding",
        normalize_music=True,
        music_credits={"vid00000001": "Artist - Song"},
    )
    assert len(changes) == 1
    new_desc = changes[0].new_description
    assert "With Holli" in new_desc
    assert "🎵 Music: Artist - Song" in new_desc
    assert "@holgithegreat" not in new_desc
    assert "#drone" in new_desc
