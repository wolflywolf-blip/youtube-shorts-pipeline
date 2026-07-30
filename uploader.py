"""
YouTube uploader using Google API v3 with OAuth token refresh.
"""
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Optional

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

from config import TOKEN_CACHE, CLIENT_SECRET, SCOPES, SCHEDULE_SLOTS, YOUTUBE_CATEGORY_ID
from state import load_stats, save_stats

log = logging.getLogger("uploader")

_TUNISIA_TZ = timezone(timedelta(hours=1))  # UTC+1 year-round


def _get_authenticated_service():
    """Return an authenticated YouTube v3 service object, refreshing token as needed."""
    creds = None
    if TOKEN_CACHE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_CACHE), SCOPES)
        except Exception as e:
            log.warning(f"Could not load token.json: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            log.info("Refreshing expired access token...")
            try:
                creds.refresh(Request())
            except Exception as e:
                log.warning(f"Token refresh failed ({e}); will re-authenticate.")
                creds = None

        if not creds:
            if not CLIENT_SECRET.exists():
                raise FileNotFoundError(f"client_secret.json not found at {CLIENT_SECRET}")
            log.info("No valid token — opening browser for OAuth consent...")
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
            creds = flow.run_local_server(port=0)

        # Persist new/updated token
        TOKEN_CACHE.write_text(creds.to_json())
        log.info(f"Token saved to {TOKEN_CACHE}")

    return build("youtube", "v3", credentials=creds)


def _next_schedule_slot() -> datetime:
    """Compute the next available publishAt time (Tunisia noon or 19:00)."""
    now = datetime.now(_TUNISIA_TZ)
    today = now.date()

    for hour, minute in SCHEDULE_SLOTS:
        candidate = datetime.combine(today, datetime.min.time().replace(hour=hour, minute=minute), _TUNISIA_TZ)
        if candidate > now + timedelta(minutes=5):  # at least 5 min ahead
            return candidate.astimezone(timezone.utc)

    # If today's slots are gone, use first slot tomorrow
    tomorrow = today + timedelta(days=1)
    hour, minute = SCHEDULE_SLOTS[0]
    candidate = datetime.combine(tomorrow, datetime.min.time().replace(hour=hour, minute=minute), _TUNISIA_TZ)
    return candidate.astimezone(timezone.utc)


def upload_video(file_path: Path, title: str, description: str, tags: list[str],
                 category_id: str = YOUTUBE_CATEGORY_ID,
                 publish_at: Optional[datetime] = None) -> str:
    """
    Upload a video to YouTube as a Short, scheduled for the next available slot.

    Args:
        file_path: Path to the final .mp4
        title: Video title (max 100 chars)
        description: Video description
        tags: List of tags
        category_id: YouTube category ID (default: 15 - Pets & Animals)
        publish_at: Optional specific publish time (RFC 3339). If None, uses next schedule slot.

    Returns:
        YouTube video ID on success.

    Raises:
        RuntimeError on upload failure.
    """
    youtube = _get_authenticated_service()

    if publish_at is None:
        publish_at = _next_schedule_slot()
    
    publish_at_rfc3339 = publish_at.isoformat().replace("+00:00", "Z")
    privacy_status = "private" if publish_at else "public"

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            "publishAt": publish_at_rfc3339,
        },
    }

    media = MediaFileUpload(str(file_path), mimetype="video/mp4", resumable=True, chunksize=1024*1024)

    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    log.info(f"Uploading {file_path.name}...")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            pct = int(status.resumable_progress / status.total_size * 100)
            log.info(f"  {pct}%")

    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"Upload succeeded but no video ID returned: {response}")

    # Update stats
    stats = load_stats()
    stats["uploads"] += 1
    stats["last_run"] = datetime.now(timezone.utc).isoformat()
    save_stats(stats)

    log.info(f"✅ Upload complete! Video ID: {video_id}")
    log.info(f"  Scheduled for: {publish_at_rfc3339}")
    return video_id


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    if len(sys.argv) != 2:
        print("Usage: python uploader.py <path_to_video>")
        sys.exit(1)
    vid = Path(sys.argv[1])
    if not vid.exists():
        print(f"File not found: {vid}")
        sys.exit(1)
    print(upload_video(vid, "Test Upload", "Test description #Shorts", ["shorts", "test"]))