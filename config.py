"""
Central configuration for YouTube Shorts pipeline.
All paths, secrets references, and constants live here.
"""
from pathlib import Path

# ─── Project Root ──────────────────────────────────────────────────────────────
ROOT = Path(__file__).parent.resolve()

# ─── Working directories ───────────────────────────────────────────────────────
WORK_DIR        = ROOT / "work"
RAW_DIR         = WORK_DIR / "raw"
EDITED_DIR      = WORK_DIR / "edited"
THUMBNAIL_DIR   = WORK_DIR / "thumbnail"

# ─── Secrets & credentials (NOT committed) ─────────────────────────────────────
SECRETS_DIR     = ROOT / "secrets"
COOKIES_DIR     = ROOT / "cookies"

CLIENT_SECRET   = SECRETS_DIR / "client_secret.json"      # Google OAuth client secret
TOKEN_CACHE     = SECRETS_DIR / "token.json"              # Cached YouTube OAuth token
IG_COOKIES_FILE = COOKIES_DIR / "ig_cookies.json"         # Exported Instagram cookies
YT_COOKIE_NETSCAPE = COOKIES_DIR / "yt_cookies_netscape.txt"  # Netscape format for yt-dlp

# ─── Assets ────────────────────────────────────────────────────────────────────
SFX_DIR         = ROOT / "sfx"
ASSETS_DIR      = ROOT / "assets"

# ─── State persistence ─────────────────────────────────────────────────────────
STATE_DIR       = ROOT / "state"
USED_REELS_FILE = STATE_DIR / "used_reels.json"
STATS_FILE      = STATE_DIR / "stats.json"
USED_TITLES_JSON= STATE_DIR / "used_titles.json"
UPLOAD_HISTORY_JSON = STATE_DIR / "upload_history.json"
DOWNLOAD_ARCHIVE = STATE_DIR / "download_archive.txt"

# ─── Telegram (optional) ───────────────────────────────────────────────────────
TELEGRAM_JSON   = SECRETS_DIR / "telegram.json"           # {"bot_token": "...", "chat_id": "..."}

# ─── YouTube Data API v3 scopes ────────────────────────────────────────────────
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

# ─── Pipeline parameters ───────────────────────────────────────────────────────
TARGET_REELS          = 20      # reels to scrape per run
MAX_DOWNLOAD_ATTEMPTS = 15      # how many candidates to try downloading
MIN_CLIPS_FOR_COMPILATION = 5   # must have at least this many good clips
MAX_REEL_DURATION_S = 90      # skip reels longer than this

# ─── FFmpeg / Video constants ──────────────────────────────────────────────────
TARGET_RESOLUTION = (1080, 1920)   # 9:16 Shorts
TARGET_FPS        = 30
TARGET_DURATION_S = 45             # final compilation target ~45s
CLIP_MAX_DURATION = 15             # per-clip cap
CLIP_MIN_DURATION = 3              # per-clip floor

# Loudness normalisation (EBU R128)
LOUDNORM_FILTER = "loudnorm=I=-14:TP=-1:LRA=11:print_format=summary"
FFMPEG_COLOR_FILTER = "eq=contrast=1.1:saturation=1.3"

REAL_AUDIO_VOL = 0.40
SFX_VOL = 0.9
FREEZE_DUR = 1.0

# ─── Fonts (Impact preferred for meme-style text) ──────────────────────────────
FONT_PRIMARY   = "Impact"
FONT_FALLBACK_PATH = ASSETS_DIR / "fallback.ttf"

# ─── Schedule ──────────────────────────────────────────────────────────────────
SCHEDULE_SLOTS = [(12, 0), (19, 0)]  # 12:00 and 19:00 Tunisia time (UTC+1)
YOUTUBE_CATEGORY_ID = "15" # Pets & Animals

# Ensure directories exist
for d in [RAW_DIR, EDITED_DIR, THUMBNAIL_DIR, SFX_DIR, ASSETS_DIR, STATE_DIR, SECRETS_DIR, COOKIES_DIR]:
    d.mkdir(parents=True, exist_ok=True)