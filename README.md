# YouTube Shorts Automation Pipeline

**Fully automated pipeline: scrape Instagram Reels → download → edit → upload to YouTube Shorts on a schedule. No manual intervention.**

## What It Does

1. **Scrape** — Selenium browser automation scrapes Instagram Reels from target accounts
2. **Download** — yt-dlp downloads the source clips in highest quality
3. **Edit** — FFmpeg pipeline cuts 5 clips into a countdown compilation (3+3+4+4+5 = 19s) with hard cuts + whoosh SFX transitions
4. **Generate Titles** — AI-generated SEO-optimized titles for each upload
5. **Upload** — YouTube Data API v3 uploads the final video with auto-scheduling
6. **Notify** — Telegram bot sends upload confirmation with video link
7. **State** — Tracks used clips, titles, upload history to prevent duplicates

## Architecture

```
run_pipeline.py     ← Entry point — runs the full pipeline end-to-end
├── ig_scraper.py   ← Selenium Instagram Reels scraper
├── downloader.py   ← yt-dlp wrapper for download + dedup
├── editor.py       ← FFmpeg 5-clip countdown editor (hard cuts + SFX)
├── title_gen.py    ← SEO title generation
├── uploader.py     ← YouTube Data API v3 upload + schedule
├── telegram_bot.py ← Telegram notification
├── state.py        ← JSON-based state persistence (used clips/titles/history)
├── config.py       ← Central config (paths, secrets references, constants)
└── logging_setup.py ← Structured logging
```

## Setup

### Prerequisites
- Python 3.11+
- FFmpeg installed and on PATH
- Google Cloud project with YouTube Data API v3 enabled
- Instagram account (for scraping — cookies exported from browser)

### Installation

```bash
git clone https://github.com/ahmednaifar/youtube-shorts-pipeline.git
cd youtube-shorts-pipeline
pip install -r requirements.txt
```

### Secrets Setup

Create a `secrets/` directory (gitignored) with:

```
secrets/
├── client_secret.json    ← Google OAuth client secret (from Google Cloud Console)
└── telegram.json         ← {"bot_token": "...", "chat_id": "..."} (optional)
```

Create a `cookies/` directory with:
```
cookies/
└── ig_cookies.json      ← Exported Instagram cookies (from browser extension)
```

### Configuration

All paths and constants are in `config.py`. Key settings:
- `SECRETS_DIR` — where your OAuth secrets live
- `COOKIES_DIR` — where your Instagram cookies live
- `SFX_DIR` — directory containing `whoosh.wav` for transitions
- `STATE_DIR` — pipeline state files (upload history, used clips, etc.)

### Running

```bash
python run_pipeline.py
```

The pipeline runs end-to-end: scrape → download → edit → upload → notify.

## Scheduling

This pipeline is designed to run on a schedule (e.g., via cron or Task Scheduler). Each run produces one scheduled Short. State files prevent duplicate content across runs.

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Browser automation | Selenium WebDriver |
| Video download | yt-dlp |
| Video editing | FFmpeg (subprocess) |
| YouTube upload | google-api-python-client (Data API v3) |
| Notifications | Telegram Bot API |
| State | JSON files |
| Auth | Google OAuth 2.0 |

## Notes

- This project is for personal automation. Ensure you have rights to any content you repurpose.
- Instagram scraping requires valid session cookies — export them from your browser.
- YouTube API quota: 10,000 units/day (each upload costs ~1600 units = ~6 uploads/day max).

## License

MIT — see [LICENSE](LICENSE)
