"""OAuth2 credential management and authenticated YouTube service factory."""

import logging
from pathlib import Path
from typing import Any

import google_auth_httplib2
import httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from src.exceptions import YouTubeApiError
from src.models import AuthStatus

logger = logging.getLogger(__name__)

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
API_SERVICE_NAME = "youtube"
API_VERSION = "v3"
API_TIMEOUT_SEC = 30
DEFAULT_CLIENT_SECRETS = "client_secret.json"
DEFAULT_OAUTH_CACHE_FILE = ".yt_token.json"


def inspect_auth_status(client_secrets: Path, token_path: Path) -> AuthStatus:
    """Inspect local OAuth files without launching a browser."""
    secrets_exists = client_secrets.is_file()
    token_exists = token_path.is_file()
    valid = False
    expired = False
    has_refresh = False
    if token_exists:
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPES)
            valid = bool(creds.valid)
            expired = bool(creds.expired)
            has_refresh = bool(creds.refresh_token)
        except (OSError, ValueError) as exc:
            logger.warning("Could not parse token file %s: %s", token_path, exc)
    return AuthStatus(
        client_secrets_path=str(client_secrets),
        client_secrets_exists=secrets_exists,
        token_path=str(token_path),
        token_exists=token_exists,
        token_valid=valid,
        token_expired=expired,
        has_refresh_token=has_refresh,
    )


def save_credentials(token_path: Path, creds: Credentials) -> None:
    """Persist OAuth2 credentials JSON to token_path."""
    token_path.write_text(creds.to_json(), encoding="utf-8")


def run_oauth_flow(client_secrets: Path, token_path: Path) -> Credentials:
    """Run local desktop OAuth2 browser flow and save token cache."""
    if not client_secrets.is_file():
        raise YouTubeApiError(
            f"OAuth client secrets file not found: {client_secrets}. "
            "See README.md for free YouTube Data API setup."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), YOUTUBE_SCOPES)
    creds = flow.run_local_server(port=0)
    save_credentials(token_path, creds)
    return creds


def load_credentials(client_secrets: Path, token_path: Path) -> Credentials:
    """Load cached credentials, refresh if expired, or start OAuth flow."""
    creds: Credentials | None = None
    if token_path.is_file():
        creds = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        save_credentials(token_path, creds)
        return creds
    return run_oauth_flow(client_secrets, token_path)


def build_youtube_service(creds: Credentials) -> Any:
    """Build YouTube Data API v3 resource client with explicit HTTP timeout."""
    authorized_http = google_auth_httplib2.AuthorizedHttp(
        creds, http=httplib2.Http(timeout=API_TIMEOUT_SEC)
    )
    return build(API_SERVICE_NAME, API_VERSION, http=authorized_http, cache_discovery=False)
