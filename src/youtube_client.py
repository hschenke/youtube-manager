"""YouTube Data API v3 client for channel inventory and video updates."""

import logging
import os
from pathlib import Path
from typing import Any

from googleapiclient.errors import HttpError

from src import youtube_auth
from src.exceptions import YouTubeApiError
from src.inventory import parse_channel_video
from src.models import AuthStatus, ChannelInfo, ChannelVideo
from src.youtube_auth import DEFAULT_CLIENT_SECRETS, DEFAULT_OAUTH_CACHE_FILE, YOUTUBE_SCOPES

logger = logging.getLogger(__name__)
VIDEO_BATCH_SIZE = 50
PLAYLIST_PAGE_SIZE = 50
MUTABLE_SNIPPET_KEYS = (
    "title", "description", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage",
)
__all__ = ["DEFAULT_CLIENT_SECRETS", "DEFAULT_OAUTH_CACHE_FILE", "YOUTUBE_SCOPES", "YouTubeClient"]


class YouTubeClient:
    """OAuth2-authenticated wrapper around YouTube Data API v3."""

    def __init__(
        self,
        client_secrets_path: Path | None = None,
        token_path: Path | None = None,
    ) -> None:
        self._client_secrets = client_secrets_path or Path(
            os.getenv("YT_CLIENT_SECRETS", DEFAULT_CLIENT_SECRETS)
        )
        self._token_path = token_path or Path(
            os.getenv("YT_TOKEN_FILE", DEFAULT_OAUTH_CACHE_FILE)
        )
        self._service: Any | None = None

    def get_auth_status(self) -> AuthStatus:
        """Inspect local OAuth files without launching a browser."""
        return youtube_auth.inspect_auth_status(self._client_secrets, self._token_path)

    def _get_service(self) -> Any:
        if self._service is None:
            creds = youtube_auth.load_credentials(self._client_secrets, self._token_path)
            self._service = youtube_auth.build_youtube_service(creds)
        return self._service

    def get_service(self) -> Any:
        """Return the authenticated YouTube Data API v3 resource."""
        return self._get_service()

    def authenticate(self, force_reauth: bool = False) -> ChannelInfo:
        """Authorize via OAuth2 if needed and verify access by reading the channel."""
        if force_reauth:
            creds = youtube_auth.run_oauth_flow(self._client_secrets, self._token_path)
            self._service = youtube_auth.build_youtube_service(creds)
        return self.get_my_channel()

    def get_my_channel(self) -> ChannelInfo:
        """Return metadata and uploads playlist ID for the authenticated channel."""
        try:
            response = (
                self._get_service()
                .channels()
                .list(part="snippet,contentDetails,statistics", mine=True)
                .execute()
            )
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API channel lookup failed: {exc}") from exc
        items = response.get("items") or []
        if not items:
            raise YouTubeApiError("No YouTube channel found for the authenticated account.")
        item = items[0]
        snippet = item.get("snippet") or {}
        related = (item.get("contentDetails") or {}).get("relatedPlaylists") or {}
        uploads_id = str(related.get("uploads") or "")
        if not uploads_id:
            raise YouTubeApiError("Authenticated channel has no uploads playlist ID.")
        stats = item.get("statistics") or {}
        return ChannelInfo(
            channel_id=str(item.get("id") or ""),
            title=str(snippet.get("title") or ""),
            custom_url=str(snippet.get("customUrl") or ""),
            uploads_playlist_id=uploads_id,
            video_count=int(stats.get("videoCount") or 0),
        )

    def list_playlist_video_ids(self, playlist_id: str, limit: int | None = None) -> list[str]:
        """Paginate through playlistItems.list and return deduplicated video IDs."""
        video_ids: list[str] = []
        seen: set[str] = set()
        page_token: str | None = None
        while limit is None or len(video_ids) < limit:
            page_size = (
                PLAYLIST_PAGE_SIZE
                if limit is None
                else min(PLAYLIST_PAGE_SIZE, limit - len(video_ids))
            )
            try:
                response = (
                    self._get_service().playlistItems().list(
                        part="contentDetails", playlistId=playlist_id,
                        maxResults=page_size, pageToken=page_token,
                    ).execute()
                )
            except HttpError as exc:
                raise YouTubeApiError(f"Playlist listing failed for {playlist_id}: {exc}") from exc
            for entry in response.get("items") or []:
                vid = str((entry.get("contentDetails") or {}).get("videoId") or "")
                if vid and vid not in seen:
                    seen.add(vid)
                    video_ids.append(vid)
            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return video_ids[:limit] if limit is not None else video_ids

    def get_videos_batch(self, video_ids: list[str]) -> list[dict[str, Any]]:
        """Fetch videos.list items in batches of 50 preserving requested order."""
        if not video_ids:
            return []
        by_id: dict[str, dict[str, Any]] = {}
        for start in range(0, len(video_ids), VIDEO_BATCH_SIZE):
            chunk = video_ids[start : start + VIDEO_BATCH_SIZE]
            try:
                response = (
                    self._get_service()
                    .videos()
                    .list(part="snippet,contentDetails,status,statistics", id=",".join(chunk))
                    .execute()
                )
            except HttpError as exc:
                raise YouTubeApiError(f"YouTube API batch read failed: {exc}") from exc
            for item in response.get("items") or []:
                by_id[str(item["id"])] = item
        ordered: list[dict[str, Any]] = []
        for vid in video_ids:
            if vid in by_id:
                ordered.append(by_id[vid])
            else:
                logger.warning("Video %s missing from videos.list batch response", vid)
        return ordered

    def list_channel_videos(
        self, limit: int | None = None
    ) -> tuple[ChannelInfo, list[ChannelVideo]]:
        """Fetch channel info and all uploaded videos via YouTube Data API."""
        channel = self.get_my_channel()
        video_ids = self.list_playlist_video_ids(channel.uploads_playlist_id, limit=limit)
        return channel, [parse_channel_video(item) for item in self.get_videos_batch(video_ids)]

    def get_video_snippet(self, video_id: str) -> dict[str, Any]:
        """Fetch the current snippet dictionary for a YouTube video."""
        try:
            response = self._get_service().videos().list(part="snippet", id=video_id).execute()
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API read failed for {video_id}: {exc}") from exc
        items = response.get("items") or []
        if not items:
            raise YouTubeApiError(f"Video not found or inaccessible via API: {video_id}")
        return dict(items[0]["snippet"])

    def update_video_snippet(
        self,
        video_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update selected mutable snippet fields while preserving existing ones."""
        current = self.get_video_snippet(video_id)
        payload = {key: current[key] for key in MUTABLE_SNIPPET_KEYS if key in current}
        if title is not None:
            payload["title"] = title
        if description is not None:
            payload["description"] = description
        if tags is not None:
            payload["tags"] = tags
        try:
            self._get_service().videos().update(
                part="snippet", body={"id": video_id, "snippet": payload}
            ).execute()
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API update failed for {video_id}: {exc}") from exc
        return payload

    def update_video_description(self, video_id: str, new_description: str) -> None:
        """Update only snippet.description while preserving all other snippet fields."""
        self.update_video_snippet(video_id, description=new_description)
        logger.info("Updated description on YouTube for %s", video_id)

    def delete_video(self, video_id: str) -> None:
        """Permanently delete a YouTube video by ID via YouTube Data API."""
        try:
            self._get_service().videos().delete(id=video_id).execute()
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API delete failed for {video_id}: {exc}") from exc
        logger.info("Deleted video on YouTube: %s", video_id)
