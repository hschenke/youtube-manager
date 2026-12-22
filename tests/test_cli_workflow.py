"""Unit tests for CLI workflow and apply_csv_updates isolation."""

import json
from pathlib import Path

from src import cli, cli_commands
from src.exceptions import YouTubeApiError
from src.models import AuthStatus, ChannelInfo, ChannelVideo, ScanRow
from src.pipeline import apply_csv_updates
from src.storage import write_scan_rows


class _FakeYouTubeClient:
    def __init__(self, fail_id: str | None = None) -> None:
        self.fail_id = fail_id
        self.updated: dict[str, str] = {}
        self.snippets: dict[str, str] = {
            "1ZKQDTvFBZ4": "Views\n\nMusic:\n\n#drone",
            "abcdefghijk": "Views\n\nMusic:\nExisting Artist - Song\n\n#drone",
        }

    def get_video_snippet(self, video_id: str) -> dict[str, str]:
        if video_id == self.fail_id:
            raise YouTubeApiError("Simulated API error")
        return {"title": "Test", "description": self.snippets.get(video_id, "")}

    def update_video_description(self, video_id: str, new_description: str) -> None:
        self.updated[video_id] = new_description


def _sample_rows() -> list[ScanRow]:
    return [
        ScanRow(
            video_id="1ZKQDTvFBZ4",
            url="https://www.youtube.com/watch?v=1ZKQDTvFBZ4",
            title="Video 1",
            status="matched",
            artist="Artist 1",
            track_title="Song 1",
            music_credit="Artist 1 - Song 1",
            sample_offset_sec="30",
            has_existing_music=False,
            existing_music="",
            apply="yes",
            notes="",
        ),
        ScanRow(
            video_id="abcdefghijk",
            url="https://www.youtube.com/watch?v=abcdefghijk",
            title="Video 2",
            status="matched",
            artist="Artist 2",
            track_title="Song 2",
            music_credit="Artist 2 - Song 2",
            sample_offset_sec="30",
            has_existing_music=True,
            existing_music="Existing Artist - Song",
            apply="yes",
            notes="",
        ),
        ScanRow(
            video_id="zzzzzzzzzzz",
            url="https://www.youtube.com/watch?v=zzzzzzzzzzz",
            title="Video 3",
            status="no_match",
            artist="",
            track_title="",
            music_credit="",
            sample_offset_sec="",
            has_existing_music=False,
            existing_music="",
            apply="no",
            notes="",
        ),
    ]


def test_apply_dry_run_and_execute_isolation() -> None:
    rows = _sample_rows()
    dry = apply_csv_updates(rows, yt_client=None, execute=False, overwrite=False)
    assert dry.updated == 2
    assert dry.skipped == 1
    assert dry.failed == 0

    fake = _FakeYouTubeClient(fail_id="abcdefghijk")
    live = apply_csv_updates(rows, yt_client=fake, execute=True, overwrite=False)
    assert live.updated == 1
    assert live.skipped == 1
    assert live.failed == 1
    assert "🎵 Music: Artist 1 - Song 1" in fake.updated["1ZKQDTvFBZ4"]


def test_cli_scan_and_apply_mocked(tmp_path: Path, monkeypatch) -> None:
    csv_path = tmp_path / "out.csv"
    rows = _sample_rows()[:1]

    monkeypatch.setattr(cli, "check_ffmpeg_available", lambda: "ffmpeg")
    monkeypatch.setattr(cli, "scan_youtube_videos", lambda *a, **kw: rows)

    exit_scan = cli.main(["scan", "--videos", "1ZKQDTvFBZ4", "--output", str(csv_path)])
    assert exit_scan == 0
    assert csv_path.is_file()

    write_scan_rows(csv_path, rows)
    exit_apply = cli.main(["apply", "--input", str(csv_path)])
    assert exit_apply == 0


def test_apply_writes_backup_before_update(tmp_path: Path) -> None:
    rows = _sample_rows()[:1]
    fake = _FakeYouTubeClient()
    summary = apply_csv_updates(rows, yt_client=fake, execute=True, backup_dir=tmp_path)
    assert summary.updated == 1
    backup_files = list(tmp_path.glob("*_apply.json"))
    assert len(backup_files) == 1
    payload = json.loads(backup_files[0].read_text(encoding="utf-8"))
    assert payload["count"] == 1
    assert payload["items"][0]["video_id"] == "1ZKQDTvFBZ4"
    assert payload["items"][0]["snippet"]["description"] == "Views\n\nMusic:\n\n#drone"


def test_cli_auth_and_inventory_mocked(tmp_path: Path, monkeypatch) -> None:
    channel = ChannelInfo(
        channel_id="UCDhClHKY5pdGsnnxbSD1JtA",
        title="Coastal Cinema",
        custom_url="@coastalcinema",
        uploads_playlist_id="UUDhClHKY5pdGsnnxbSD1JtA",
        video_count=1,
    )
    videos = [
        ChannelVideo(
            video_id="1ZKQDTvFBZ4",
            title="Test",
            description="Desc",
            published_at="2026-01-01T00:00:00Z",
            privacy_status="public",
            category_id="22",
            tags=("drone",),
            duration_sec=40,
            view_count=12,
            like_count=1,
            comment_count=0,
            is_short_candidate=True,
        )
    ]

    class _MockClient:
        def __init__(self, client_secrets_path=None, token_path=None) -> None:
            pass

        def get_auth_status(self) -> AuthStatus:
            return AuthStatus(
                "client_secret.json", True, ".yt_token.json", False, False, False, False
            )

        def authenticate(self, force_reauth: bool = False) -> ChannelInfo:
            return channel

        def list_channel_videos(self, limit: int | None = None):
            return channel, videos

    monkeypatch.setattr(cli_commands, "YouTubeClient", _MockClient)
    assert cli.main(["auth", "--status"]) == 0
    assert cli.main(["auth"]) == 0

    out_json = tmp_path / "inv.json"
    out_csv = tmp_path / "inv.csv"
    assert cli.main(["inventory", "--output", str(out_json), "--csv", str(out_csv)]) == 0
    assert out_json.is_file()
    assert out_csv.is_file()
