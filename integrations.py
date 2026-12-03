import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)
MAX_INSTAGRAM_UPLOAD_BYTES = 100 * 1024 * 1024


class IntegrationError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _request_json(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[dict[str, str]] = None,
    method: Optional[str] = None,
) -> dict[str, Any]:
    request = Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urlopen(request, timeout=60) as response:
            body = response.read()
        result = json.loads(body.decode("utf-8"))
    except HTTPError as error:
        logger.error("External API returned HTTP %s", error.code)
        raise IntegrationError("An external API request failed.") from error
    except URLError as error:
        logger.error("External API connection failed: %s", error.reason)
        raise IntegrationError("Could not connect to an external API.") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        logger.exception("External API returned invalid JSON")
        raise IntegrationError("An external API returned an invalid response.") from error
    if not isinstance(result, dict):
        raise IntegrationError("An external API returned an invalid response.")
    if "error" in result:
        logger.error("External API returned an error response")
        raise IntegrationError("An external API rejected the request.")
    return result


def research_youtube(topic: Optional[str], limit: int = 10) -> list[dict[str, Any]]:
    api_key = os.environ.get("YOUTUBE_API_KEY")
    if not api_key:
        raise IntegrationError("Set YOUTUBE_API_KEY to enable YouTube research.", 503)

    query = "Hindi comedy Shorts"
    if topic:
        query = f"{query} {topic}"

    search_params = urlencode(
        {
            "part": "snippet",
            "type": "video",
            "regionCode": "IN",
            "relevanceLanguage": "hi",
            "order": "viewCount",
            "publishedAfter": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),
            "maxResults": min(max(limit, 1), 10),
            "q": query,
            "key": api_key,
        }
    )
    search_result = _request_json(
        f"https://www.googleapis.com/youtube/v3/search?{search_params}"
    )
    video_ids = [
        item.get("id", {}).get("videoId")
        for item in search_result.get("items", [])
        if item.get("id", {}).get("videoId")
    ]
    if not video_ids:
        return []

    details_params = urlencode(
        {
            "part": "snippet,statistics",
            "id": ",".join(video_ids),
            "key": api_key,
        }
    )
    details_result = _request_json(
        f"https://www.googleapis.com/youtube/v3/videos?{details_params}"
    )
    results = []
    now = datetime.now(timezone.utc)
    for item in details_result.get("items", []):
        snippet = item.get("snippet", {})
        statistics = item.get("statistics", {})
        published_at = snippet.get("publishedAt", "")
        try:
            published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
            age_days = max((now - published).total_seconds() / 86400, 1)
        except ValueError:
            age_days = 1
        view_count = int(statistics.get("viewCount", 0))
        video_id = item.get("id", "")
        results.append(
            {
                "video_id": video_id,
                "title": snippet.get("title", ""),
                "channel": snippet.get("channelTitle", ""),
                "published_at": published_at,
                "views": view_count,
                "views_per_day": round(view_count / age_days),
                "url": f"https://www.youtube.com/watch?v={video_id}",
            }
        )
    return sorted(results, key=lambda video: video["views_per_day"], reverse=True)


def youtube_publish_configured() -> bool:
    client_file = Path(
        os.environ.get("YOUTUBE_CLIENT_SECRETS_FILE", "secrets/youtube-client-secret.json")
    )
    return client_file.is_file()


def instagram_publish_configured() -> bool:
    return all(
        os.environ.get(name)
        for name in ("META_ACCESS_TOKEN", "META_IG_USER_ID", "META_GRAPH_API_VERSION")
    )


def publish_youtube(
    video_path: str,
    title: str,
    caption: str,
    hashtags: list[str],
) -> str:
    client_file = Path(
        os.environ.get("YOUTUBE_CLIENT_SECRETS_FILE", "secrets/youtube-client-secret.json")
    )
    token_file = Path(os.environ.get("YOUTUBE_TOKEN_FILE", "data/youtube-token.json"))
    if not client_file.is_file():
        raise IntegrationError(
            "Add a Google OAuth Desktop client JSON at YOUTUBE_CLIENT_SECRETS_FILE.", 503
        )

    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.auth.exceptions import GoogleAuthError
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload
        from oauthlib.oauth2.rfc6749.errors import OAuth2Error
    except ImportError as error:
        raise IntegrationError("Install the YouTube API dependencies from requirements.txt.", 503) from error

    scopes = ["https://www.googleapis.com/auth/youtube.upload"]
    credentials = None
    try:
        if token_file.is_file():
            credentials = Credentials.from_authorized_user_file(str(token_file), scopes)
        if not credentials or not credentials.valid:
            if credentials and credentials.expired and credentials.refresh_token:
                credentials.refresh(GoogleRequest())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(str(client_file), scopes)
                credentials = flow.run_local_server(port=0)
            token_file.parent.mkdir(parents=True, exist_ok=True)
            token_file.write_text(credentials.to_json(), encoding="utf-8")
    except (OSError, ValueError, GoogleAuthError, OAuth2Error) as error:
        logger.exception("YouTube OAuth authorization failed")
        raise IntegrationError("YouTube authorization failed. Check OAuth setup and sign in again.", 401) from error

    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    description = caption
    if hashtags:
        description = f"{caption}\n\n{' '.join('#' + tag.lstrip('#') for tag in hashtags)}"
    request_body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": [tag.lstrip("#") for tag in hashtags[:15]],
            "categoryId": "23",
            "defaultLanguage": "hi",
        },
        "status": {
            "privacyStatus": os.environ.get("YOUTUBE_PRIVACY_STATUS", "public"),
        },
    }
    try:
        result = youtube.videos().insert(
            part="snippet,status",
            body=request_body,
            media_body=MediaFileUpload(video_path, chunksize=8 * 1024 * 1024, resumable=True),
        ).execute()
    except HttpError as error:
        logger.error("YouTube upload failed with HTTP %s", error.resp.status)
        raise IntegrationError("YouTube rejected the upload.") from error
    except (OSError, ValueError) as error:
        logger.exception("Could not read YouTube publishing credentials or video")
        raise IntegrationError("Could not prepare the YouTube upload.") from error
    video_id = result.get("id")
    if not video_id:
        raise IntegrationError("YouTube did not return an uploaded video ID.")
    return video_id


def publish_instagram(
    video_path: str,
    caption: str,
) -> str:
    access_token = os.environ.get("META_ACCESS_TOKEN")
    instagram_user_id = os.environ.get("META_IG_USER_ID")
    api_version = os.environ.get("META_GRAPH_API_VERSION")
    if not access_token or not instagram_user_id or not api_version:
        raise IntegrationError(
            "Set META_ACCESS_TOKEN, META_IG_USER_ID, and META_GRAPH_API_VERSION.", 503
        )

    path = Path(video_path)
    file_size = path.stat().st_size
    if file_size > MAX_INSTAGRAM_UPLOAD_BYTES:
        raise IntegrationError("The rendered video exceeds the 100 MB Instagram upload limit.", 413)

    graph_base = f"https://graph.facebook.com/{api_version}"
    container_params = urlencode(
        {
            "media_type": "REELS",
            "upload_type": "resumable",
            "share_to_feed": "true",
            "caption": caption[:2200],
            "access_token": access_token,
        }
    )
    container = _request_json(
        f"{graph_base}/{instagram_user_id}/media?{container_params}",
        data=b"",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    container_id = container.get("id")
    if not container_id:
        raise IntegrationError("Instagram did not return a media container ID.")

    upload_url = f"https://rupload.facebook.com/ig-api-upload/{api_version}/{container_id}"
    try:
        request = Request(
            upload_url,
            data=path.read_bytes(),
            headers={
                "Authorization": f"OAuth {access_token}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            method="POST",
        )
        with urlopen(request, timeout=180) as response:
            upload_result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        logger.error("Instagram video upload returned HTTP %s", error.code)
        raise IntegrationError("Instagram video upload failed.") from error
    except URLError as error:
        logger.error("Instagram video upload connection failed: %s", error.reason)
        raise IntegrationError("Could not connect to Instagram video upload.") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        logger.exception("Instagram returned an invalid upload response")
        raise IntegrationError("Instagram returned an invalid upload response.") from error
    if upload_result.get("error"):
        raise IntegrationError("Instagram rejected the video upload.")

    status_url = f"{graph_base}/{container_id}?{urlencode({'fields': 'status_code', 'access_token': access_token})}"
    status = ""
    for attempt in range(30):
        status_response = _request_json(status_url)
        status = status_response.get("status_code", "")
        if status in ("FINISHED", "ERROR", "EXPIRED"):
            break
        time.sleep(2)
    if status != "FINISHED":
        raise IntegrationError(f"Instagram video processing did not finish (status: {status or 'unknown'}).")

    publish_params = urlencode({"creation_id": container_id, "access_token": access_token})
    published = _request_json(
        f"{graph_base}/{instagram_user_id}/media_publish?{publish_params}",
        data=b"",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    media_id = published.get("id")
    if not media_id:
        raise IntegrationError("Instagram did not return a published media ID.")
    return media_id
