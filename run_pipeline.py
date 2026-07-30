"""
Main pipeline orchestrator.
Runs: scrape -> download -> edit -> upload -> notify.
"""
import sys
import traceback
import datetime
import logging
from pathlib import Path

from logging_setup import setup_logging
setup_logging()
log = logging.getLogger("pipeline")

from config import ROOT, YOUTUBE_CATEGORY_ID
from state import (load_used_reels, save_used_reels, load_stats, save_stats,
                   load_upload_history, save_upload_history)
from ig_scraper import scrape_reels
from downloader import download_reels
from editor import build_compilation
from title_gen import build_title, build_description, build_tags
from uploader import upload_video
from telegram_bot import send, send_status_report, start_telegram_listener
import subprocess as _subproc


def _probe_duration_safe(path) -> float:
    """Quick ffprobe duration check (used for Telegram notifications)."""
    try:
        r = _subproc.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def main() -> int:
    log.info(f"=== Pipeline started {datetime.datetime.now().isoformat()} ===")
    send("YouTube Shorts pipeline starting...")

    try:
        # Phase 1: Scrape
        log.info("Phase 1: Scraping Instagram reels...")
        candidates = scrape_reels()
        if len(candidates) < 6:
            send(f"Only {len(candidates)} reels scraped -- aborting to avoid thin compilation.")
            return 1

        # Phase 2: Download
        log.info(f"Phase 2: Downloading {len(candidates)} reels...")
        downloaded = download_reels(candidates)
        if len(downloaded) < 5:
            send(f"⚠️ Only {len(downloaded)} clips downloaded — need at least 5. Aborting.")
            return 1
        log.info(f"Downloaded {len(downloaded)} clips")

        # Sort by score (highest first) - best clips make the cut
        downloaded.sort(key=lambda d: -d.get("score", 0))
        top_scores = [f'{d["score"]:.2f}' for d in downloaded[:5]]
        log.info(f"Top clip scores: {top_scores}")

        # Phase 3: Edit / Compile
        log.info("Phase 3: Building compilation...")
        final_video = build_compilation(downloaded)
        log.info(f"Final compilation: {final_video}")

        # Phase 4: Title / Description / Tags
        title = build_title()
        description = build_description()
        tags = build_tags()
        log.info(f"Title: {title}")

        # Phase 5: Upload
        log.info("Phase 5: Uploading to YouTube...")
        # Use next schedule slot for publish_at
        from uploader import _next_schedule_slot
        publish_at = _next_schedule_slot()
        
        video_id = upload_video(
            final_video, 
            title, 
            description, 
            tags,
            category_id=YOUTUBE_CATEGORY_ID,
            publish_at=publish_at
        )
        video_url = f"https://youtu.be/{video_id}"

        # Rich Telegram notification on every upload
        final_dur = _probe_duration_safe(final_video)
        send(
            f"✅ *Upload Complete!*\n\n"
            f"🎬 *Title:* {title}\n"
            f"⏱ Duration: {final_dur:.0f}s\n"
            f"📅 Scheduled: {publish_at.isoformat().replace('+00:00', 'Z')[:16]}\n"
            f"🔗 {video_url}\n"
            f"📊 Clips used: {len(downloaded)} | Score: {top_scores[0] if top_scores else 'N/A'}"
        )
        log.info(f"Uploaded: {video_url}")

        # Persist state
        used = load_used_reels()
        used.update(d["url"] for d in downloaded)
        save_used_reels(used)

        # Update upload history
        history = load_upload_history()
        history.append({
            "video_id": video_id,
            "title": title,
            "uploaded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "url": video_url,
            "scheduled_for": publish_at.isoformat().replace("+00:00", "Z")
        })
        save_upload_history(history)

        stats = load_stats()
        stats["uploads"] += 1
        stats["last_run"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save_stats(stats)

        # Send status report
        send_status_report(stats)

        log.info("=== Pipeline finished successfully ===")
        return 0

    except Exception as e:
        tb = traceback.format_exc()
        log.error(tb)
        # Send detailed error alert to Telegram
        send(
            f"🔴 *Pipeline Crashed!*\n\n"
            f"*Error:* `{str(e)[:200]}`\n\n"
            f"```\n{tb[:1500]}\n```"
        )
        # Also try sending the status report
        try:
            send_status_report(stats)
        except Exception:
            pass

        # Record error in stats
        stats = load_stats()
        stats.setdefault("errors", []).append({
            "time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "error": str(e),
            "traceback": tb[:500]
        })
        # Keep only last 10 errors
        stats["errors"] = stats["errors"][-10:]
        save_stats(stats)
        return 1


if __name__ == "__main__":
    # Start Telegram listener for manual triggers
    start_telegram_listener()
    
    sys.exit(main())