"""Unit tests for playlist item loading, deduplicated insertion, and add-to-playlist CLI."""

import json
from pathlib import Path
from typing import Any

import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response
from src import cli, cli_media
from src.exceptions import ValidationError
from src.playlist_items import add_videos_to_playlist, load_playlist_video_ids_input

VALID_PLAYLIST_ID = "PLD8tbuzegHUgXz9hmjcUc5ggBUR9KzpPx"
VID_A = "5yz5mt7PJdE"
VID_B = "1RSX1aTWfYw"
VID_C = "j_w1UZUAA_8"


class _FakeInsertCall:
    def __init__(self, tracker: list[dict[str, Any]], fail_on: set[str], body: dict[str, Any]):
        self._tracker = tracker
        self._fail_on = fail_on
        self._body = body

    def execute(self) -> dict[str, Any]:
        vid = self._body["snippet"]["resourceId"]["videoId"]
        if vid in self._fail_on:
            raise HttpError(Response({"status": "500"}), b"Simulated API failure")
        self._tracker.append(self._body)
        return self._body


class _FakePlaylistItemsResource:
    def __init__(self, tracker: list[dict[str, Any]], fail_on: set[str]) -> None:
        self._tracker = tracker
        self._fail_on = fail_on

    def insert(self, part: str, body: dict[str, Any]) -> _FakeInsertCall:
        assert part == "snippet"
        return _FakeInsertCall(self._tracker, self._fail_on, body)


class _FakeService:
    def __init__(self, tracker: list[dict[str, Any]], fail_on: set[str]) -> None:
        self._items = _FakePlaylistItemsResource(tracker, fail_on)

    def playlistItems(self) -> _FakePlaylistItemsResource:
        return self._items


class _FakeYouTubeClient:
    def __init__(self, existing: list[str], fail_on: set[str] | None = None) -> None:
        self.existing = existing
        self.inserted: list[dict[str, Any]] = []
        self._service = _FakeService(self.inserted, fail_on or set())

    def list_playlist_video_ids(self, playlist_id: str) -> list[str]:
        assert playlist_id == VALID_PLAYLIST_ID
        return list(self.existing)

    def get_service(self) -> _FakeService:
        return self._service


def test_load_playlist_video_ids_input_formats_and_errors(tmp_path: Path) -> None:
    obj_file = tmp_path / "obj.json"
    obj_file.write_text(
        json.dumps({"playlist_id": VALID_PLAYLIST_ID, "video_ids": [VID_A, VID_A, VID_B]}),
        encoding="utf-8",
    )
    pid, vids = load_playlist_video_ids_input(obj_file)
    assert pid == VALID_PLAYLIST_ID
    assert vids == [VID_A, VID_B]

    list_file = tmp_path / "list.json"
    list_file.write_text(json.dumps([{"video_id": VID_B}, VID_C, VID_B]), encoding="utf-8")
    pid2, vids2 = load_playlist_video_ids_input(list_file)
    assert pid2 is None
    assert vids2 == [VID_B, VID_C]

    with pytest.raises(ValidationError):
        load_playlist_video_ids_input(tmp_path / "missing.json")

    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_playlist_video_ids_input(bad_file)


def test_add_videos_to_playlist_dry_run_and_limit() -> None:
    client = _FakeYouTubeClient(existing=[VID_A])
    summary = add_videos_to_playlist(
        client,
        VALID_PLAYLIST_ID,
        [VID_A, VID_B, VID_C, VID_B],
        execute=False,
        limit=1,
    )
    assert summary.total == 3
    assert summary.updated == 0
    assert summary.skipped == 3
    assert summary.failed == 0
    assert client.inserted == []


def test_add_videos_to_playlist_execute_and_error_isolation() -> None:
    client = _FakeYouTubeClient(existing=[VID_A], fail_on={VID_B})
    summary = add_videos_to_playlist(
        client,
        VALID_PLAYLIST_ID,
        [VID_A, VID_B, VID_C],
        execute=True,
    )
    assert summary.total == 3
    assert summary.updated == 1
    assert summary.skipped == 1
    assert summary.failed == 1
    assert client.inserted == [
        {
            "snippet": {
                "playlistId": VALID_PLAYLIST_ID,
                "resourceId": {"kind": "youtube#video", "videoId": VID_C},
            }
        }
    ]


def test_cli_add_to_playlist_dry_run(tmp_path: Path, monkeypatch) -> None:
    input_file = tmp_path / "add.json"
    input_file.write_text(
        json.dumps({"playlist_id": VALID_PLAYLIST_ID, "video_ids": [VID_A, VID_B]}),
        encoding="utf-8",
    )
    fake_client = _FakeYouTubeClient(existing=[VID_A])
    monkeypatch.setattr(cli_media, "YouTubeClient", lambda **kwargs: fake_client)

    code = cli.main(["add-to-playlist", "--input", str(input_file)])
    assert code == 0
    assert fake_client.inserted == []
