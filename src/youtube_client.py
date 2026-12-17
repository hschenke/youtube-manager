"""YouTube Data API v3 OAuth client for reading and updating descriptions."""

import logging
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from src.exceptions import YouTubeApiError

logger = logging.getLogger(__name__)

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
API_SERVICE_NAME = "youtube"
API_VERSION = "v3"
DEFAULT_CLIENT_SECRETS = "client_secret.json"
DEFAULT_OAUTH_CACHE_FILE = ".yt_token.json"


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

    def _load_credentials(self) -> Credentials:
        creds: Credentials | None = None
        if self._token_path.is_file():
            creds = Credentials.from_authorized_user_file(str(self._token_path), YOUTUBE_SCOPES)
        if creds and creds.valid:
            return creds
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self._save_token(creds)
            return creds
        if not self._client_secrets.is_file():
            raise YouTubeApiError(
                f"OAuth client secrets file not found: {self._client_secrets}. "
                "See README.md for free YouTube Data API setup."
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            str(self._client_secrets), YOUTUBE_SCOPES
        )
        creds = flow.run_local_server(port=0)
        self._save_token(creds)
        return creds

    def _save_token(self, creds: Credentials) -> None:
        self._token_path.write_text(creds.to_json(), encoding="utf-8")

    def _get_service(self) -> Any:
        if self._service is None:
            creds = self._load_credentials()
            self._service = build(API_SERVICE_NAME, API_VERSION, credentials=creds)
        return self._service

    def get_video_snippet(self, video_id: str) -> dict[str, Any]:
        """Fetch the current snippet dictionary for a YouTube video."""
        try:
            response = (
                self._get_service()
                .videos()
                .list(part="snippet", id=video_id)
                .execute()
            )
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API read failed for {video_id}: {exc}") from exc
        items = response.get("items") or []
        if not items:
            raise YouTubeApiError(f"Video not found or inaccessible via API: {video_id}")
        return dict(items[0]["snippet"])

    def update_video_description(self, video_id: str, new_description: str) -> None:
        """Update only snippet.description while preserving all other snippet fields."""
        snippet = self.get_video_snippet(video_id)
        snippet["description"] = new_description
        try:
            (
                self._get_service()
                .videos()
                .update(part="snippet", body={"id": video_id, "snippet": snippet})
                .execute()
            )
        except HttpError as exc:
            raise YouTubeApiError(f"YouTube API update failed for {video_id}: {exc}") from exc
        logger.info("Updated description on YouTube for %s", video_id)
