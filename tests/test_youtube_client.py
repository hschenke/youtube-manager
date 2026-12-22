"""Unit tests for YouTubeClient auth status, batching, and snippet updates."""

from pathlib import Path
from typing import Any

from src.youtube_client import YouTubeClient


class _FakeRequest:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        return self._payload


class _FakeChannelsResource:
    def list(self, **kwargs: Any) -> _FakeRequest:
        return _FakeRequest(
            {
                "items": [
                    {
                        "id": "UCDhClHKY5pdGsnnxbSD1JtA",
                        "snippet": {"title": "Coastal Cinema", "customUrl": "@coastalcinema"},
                        "contentDetails": {
                            "relatedPlaylists": {"uploads": "UUDhClHKY5pdGsnnxbSD1JtA"}
                        },
                        "statistics": {"videoCount": "2"},
                    }
                ]
            }
        )


class _FakePlaylistItemsResource:
    def list(self, **kwargs: Any) -> _FakeRequest:
        token = kwargs.get("pageToken")
        if token is None:
            return _FakeRequest(
                {
                    "items": [
                        {"contentDetails": {"videoId": "vid00000001"}},
                        {"contentDetails": {"videoId": "vid00000002"}},
                        {"contentDetails": {"videoId": "vid00000001"}},
                    ],
                    "nextPageToken": "page2",
                }
            )
        return _FakeRequest(
            {"items": [{"contentDetails": {"videoId": "vid00000003"}}]}
        )


class _FakeVideosResource:
    def __init__(self) -> None:
        self.batch_calls: list[list[str]] = []
        self.update_body: dict[str, Any] | None = None

    def list(self, **kwargs: Any) -> _FakeRequest:
        ids = str(kwargs["id"]).split(",")
        self.batch_calls.append(ids)
        if kwargs.get("part") == "snippet":
            return _FakeRequest(
                {
                    "items": [
                        {
                            "id": ids[0],
                            "snippet": {
                                "title": "Old Title",
                                "description": "Old Desc",
                                "categoryId": "22",
                                "tags": ["a", "b"],
                                "defaultLanguage": "en",
                                "publishedAt": "2025-01-01T00:00:00Z",
                                "channelTitle": "ReadOnly",
                                "localized": {"title": "Old Title"},
                            },
                        }
                    ]
                }
            )
        # Return reversed order to verify ordering preservation.
        items = [
            {
                "id": vid,
                "snippet": {"title": f"T-{vid}", "description": "", "categoryId": "22"},
                "contentDetails": {"duration": "PT30S"},
                "status": {"privacyStatus": "public"},
                "statistics": {"viewCount": "10"},
            }
            for vid in reversed(ids)
        ]
        return _FakeRequest({"items": items})

    def update(self, **kwargs: Any) -> _FakeRequest:
        self.update_body = kwargs["body"]
        return _FakeRequest(kwargs["body"])

    def delete(self, **kwargs: Any) -> _FakeRequest:
        self.deleted_ids = getattr(self, "deleted_ids", [])
        self.deleted_ids.append(kwargs["id"])
        return _FakeRequest({})


class _FakeService:
    def __init__(self) -> None:
        self.videos_res = _FakeVideosResource()

    def channels(self) -> _FakeChannelsResource:
        return _FakeChannelsResource()

    def playlistItems(self) -> _FakePlaylistItemsResource:  # noqa: N802
        return _FakePlaylistItemsResource()

    def videos(self) -> _FakeVideosResource:
        return self.videos_res


def _client_with_fake_service(tmp_path: Path) -> tuple[YouTubeClient, _FakeService]:
    client = YouTubeClient(
        client_secrets_path=tmp_path / "client_secret.json",
        token_path=tmp_path / ".yt_token.json",
    )
    service = _FakeService()
    client._service = service
    return client, service


def test_get_auth_status_missing_and_invalid_token(tmp_path: Path) -> None:
    secrets_path = tmp_path / "client_secret.json"
    token_path = tmp_path / ".yt_token.json"
    client = YouTubeClient(client_secrets_path=secrets_path, token_path=token_path)

    missing = client.get_auth_status()
    assert missing.client_secrets_exists is False
    assert missing.token_exists is False
    assert missing.token_valid is False

    secrets_path.write_text("{}", encoding="utf-8")
    token_path.write_text("not-json", encoding="utf-8")
    present = client.get_auth_status()
    assert present.client_secrets_exists is True
    assert present.token_exists is True
    assert present.token_valid is False
    assert present.has_refresh_token is False


def test_channel_pagination_batching_and_order(tmp_path: Path) -> None:
    client, service = _client_with_fake_service(tmp_path)
    channel = client.get_my_channel()
    assert channel.uploads_playlist_id == "UUDhClHKY5pdGsnnxbSD1JtA"
    assert channel.video_count == 2

    all_ids = client.list_playlist_video_ids(channel.uploads_playlist_id)
    assert all_ids == ["vid00000001", "vid00000002", "vid00000003"]
    assert client.list_playlist_video_ids(channel.uploads_playlist_id, limit=2) == [
        "vid00000001",
        "vid00000002",
    ]

    many_ids = [f"v{i:010d}" for i in range(55)]
    items = client.get_videos_batch(many_ids)
    assert len(service.videos_res.batch_calls) == 2
    assert len(service.videos_res.batch_calls[0]) == 50
    assert len(service.videos_res.batch_calls[1]) == 5
    assert [item["id"] for item in items] == many_ids

    _, videos = client.list_channel_videos(limit=2)
    assert [v.video_id for v in videos] == ["vid00000001", "vid00000002"]


def test_update_video_snippet_preserves_mutable_and_strips_readonly(tmp_path: Path) -> None:
    client, service = _client_with_fake_service(tmp_path)
    updated = client.update_video_snippet("vid00000001", description="New Desc")
    assert updated == {
        "title": "Old Title",
        "description": "New Desc",
        "categoryId": "22",
        "tags": ["a", "b"],
        "defaultLanguage": "en",
    }
    assert service.videos_res.update_body == {"id": "vid00000001", "snippet": updated}


def test_delete_video_calls_api(tmp_path: Path) -> None:
    client, service = _client_with_fake_service(tmp_path)
    client.delete_video("vid00000001")
    assert service.videos_res.deleted_ids == ["vid00000001"]
