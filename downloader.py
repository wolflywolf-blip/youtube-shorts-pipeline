"""
Instagram Reel downloader using yt-dlp with cookies from JSON file.
Converts JSON cookies to Netscape format on-the-fly.
"""
import json
import logging
from typing import List, Dict

import yt_dlp

from config import (
    RAW_DIR,
    MAX_REEL_DURATION_S,
    DOWNLOAD_ARCHIVE,
    IG_COOKIES_FILE,
    STATE_DIR,
)

log = logging.getLogger("downloader")


def _calculate_score(info: dict) -> float:
    """
    Calculate a simple 'action score' based on bitrate density.
    Higher bitrate per second = more action/detail.
    Fallback: use view_count or like_count if available.
    """
    try:
        # Try to get video bitrate from format info
        formats = info.get("formats", [])
        if not formats:
            # Fallback to engagement metrics
            views = int(info.get("view_count", 0) or 0)
            likes = int(info.get("like_count", 0) or 0)
            return float(likes) * 0.1 + float(views) * 0.01

        # Find the best video format (highest resolution or bitrate)
        video_formats = [f for f in formats if f.get("vcodec") != "none"]
        if not video_formats:
            return 0.0

        # Sort by resolution (width*height) then bitrate
        video_formats.sort(
            key=lambda f: (
                f.get("width", 0) * f.get("height", 0),
                f.get("vbr", 0) or f.get("bitrate", 0),
            ),
            reverse=True,
        )
        best = video_formats[0]

        # Use bitrate if available, else estimate from resolution
        bitrate = best.get("vbr") or best.get("bitrate")
        if bitrate:
            # Convert to kbps if needed (yt-dlp often gives bps)
            if bitrate > 1000:  # Assume bps if > 1000
                bitrate_kbps = bitrate / 1000
            else:
                bitrate_kbps = bitrate
            duration = info.get("duration", 1) or 1
            return bitrate_kbps / duration  # kbps per second = action density
        else:
            # Fallback to resolution-based score
            width = best.get("width", 0) or 0
            height = best.get("height", 0) or 0
            return float(width * height) / 10000  # Normalize
    except Exception as e:
        log.debug(f"Error calculating score: {e}")
        return 0.0


def _get_cookie_file_from_json() -> str | None:
    """
    Convert Instagram cookies from JSON to Netscape format and return the path to a temporary file.
    Returns None if the cookie file doesn't exist or is empty.
    """
    if not IG_COOKIES_FILE.exists():
        log.warning("ig_cookies.json not found — downloads will likely fail")
        return None

    try:
        cookies = json.loads(IG_COOKIES_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        log.error("Failed to parse ig_cookies.json: %s", e)
        return None

    if not cookies:
        log.warning("ig_cookies.json is empty — downloads will likely fail")
        return None

    # Build Netscape cookie file lines
    netscape_lines = ["# Netscape HTTP Cookie File"]
    for cookie in cookies:
        # Required fields: domain, flag, path, secure, expiration, name, value
        domain = str(cookie.get("domain", ".instagram.com"))
        # Ensure domain starts with dot for Netscape format
        if not domain.startswith("."):
            domain = "." + domain
        # Flag: TRUE if domain starts with a dot, else FALSE
        flag = "TRUE" if domain.startswith(".") else "FALSE"
        path = str(cookie.get("path", "/"))
        # Secure: TRUE if the cookie is secure, else FALSE
        secure = "TRUE" if cookie.get("secure", False) else "FALSE"
        # Expiration: Unix timestamp (integer)
        # Instagram cookies use "expirationDate" (float) or "expiry" (int)
        expiration = cookie.get("expirationDate") or cookie.get("expiry", 0)
        try:
            expiration = int(float(expiration))
        except (ValueError, TypeError):
            expiration = 0
        name = str(cookie.get("name", ""))
        value = str(cookie.get("value", ""))
        # Skip cookies with empty name or value (invalid)
        if not name or not value:
            continue
        netscape_lines.append(
            "%s\t%s\t%s\t%s\t%d\t%s\t%s"
            % (domain, flag, path, secure, expiration, name, value)
        )

    # Write to temporary file in state directory
    cookie_file = STATE_DIR / "ig_cookies_netscape.txt"
    try:
        cookie_file.write_text("\n".join(netscape_lines), encoding="utf-8")
    except Exception as e:
        log.error("Failed to write cookie file: %s", e)
        return None
    log.info("Wrote Netscape cookie file: %s (%d cookies)", cookie_file, len(cookies))
    return str(cookie_file)


def _get_cookie_file_from_selenium() -> str | None:
    """
    Extract cookies from a Selenium browser session and convert to Netscape format.
    Returns None if failed.
    """
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager

    driver = None
    try:
        options = Options()
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--disable-features=Translate,InternetObserver")
        # Optional: run in headless mode for stability
        # options.add_argument("--headless")
        driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()),
            options=options,
        )

        # Load cookies from JSON file and inject into browser
        if not IG_COOKIES_FILE.exists():
            log.warning("ig_cookies.json not found — Selenium will start without cookies")
        else:
            try:
                cookies = json.loads(IG_COOKIES_FILE.read_text(encoding="utf-8"))
            except Exception as e:
                log.error("Failed to parse ig_cookies.json for Selenium: %s", e)
                cookies = []
            if cookies:
                driver.get("https://www.instagram.com/")
                for cookie in cookies:
                    # Prepare cookie for Selenium
                    selenium_cookie = {
                        "name": cookie.get("name", ""),
                        "value": cookie.get("value", ""),
                        "domain": cookie.get("domain", ".instagram.com"),
                        "path": cookie.get("path", "/"),
                    }
                    # Handle expiry
                    if "expirationDate" in cookie:
                        expiry = cookie["expirationDate"]
                    elif "expiry" in cookie:
                        expiry = cookie["expiry"]
                    else:
                        expiry = 0
                    try:
                        expiry = int(float(expiry))
                    except (ValueError, TypeError):
                        expiry = 0
                    if expiry > 0:
                        selenium_cookie["expiry"] = expiry
                    # Handle secure flag
                    if cookie.get("secure", False):
                        selenium_cookie["secure"] = True
                    # Add cookie if it has essential fields
                    if selenium_cookie["name"] and selenium_cookie["value"]:
                        try:
                            driver.add_cookie(selenium_cookie)
                        except Exception as e:
                            log.debug("Failed to add cookie %s: %s", cookie.get("name"), e)
                # Refresh to apply cookies
                driver.refresh()
                # Small delay to let cookies set
                import time
                time.sleep(2)

        # Get cookies from browser and convert to Netscape format
        selenium_cookies = driver.get_cookies()
        if not selenium_cookies:
            log.warning("No cookies retrieved from Selenium session")
            return None

        # Build Netscape cookie file lines
        netscape_lines = ["# Netscape HTTP Cookie File"]
        for c in sorted(selenium_cookies, key=lambda x: (x['domain'], x['path'])):
            domain = str(c.get("domain", ""))
            # Ensure domain starts with dot for Netscape format
            if not domain.startswith("."):
                domain = "." + domain
            flag = "TRUE" if domain.startswith(".") else "FALSE"
            path = str(c.get("path", "/"))
            secure = "TRUE" if c.get("secure", False) else "FALSE"
            expiry = c.get("expiry", 0)
            name = str(c.get("name", ""))
            value = str(c.get("value", ""))
            if not name or not value:
                continue
            netscape_lines.append(
                "%s\t%s\t%s\t%s\t%d\t%s\t%s"
                % (domain, flag, path, secure, expiry, name, value)
            )

        # Write to temporary file in state directory
        cookie_file = STATE_DIR / "ig_cookies_selenium.txt"
        try:
            cookie_file.write_text("\n".join(netscape_lines), encoding="utf-8")
        except Exception as e:
            log.error("Failed to write Selenium cookie file: %s", e)
            return None
        log.info(
            "Wrote Selenium-derived Netscape cookie file: %s (%d cookies)",
            cookie_file,
            len(selenium_cookies),
        )
        return str(cookie_file)
    except Exception as e:
        log.error("Failed to create Selenium cookie file: %s", e)
        return None
    finally:
        if driver:
            driver.quit()


def download_reels(reels: List[Dict]) -> List[Dict]:
    """
    Download reels using yt-dlp with cookies from JSON file (converted to Netscape).
    Falls back to Selenium-extracted cookies if JSON cookie method fails.
    Returns list of dicts: {"url": str, "path": str, "source_tag": str, "score": float}
    """
    # Try to get cookie file from JSON first
    cookiefile = _get_cookie_file_from_json()
    # If JSON cookie file fails or is None, try Selenium
    if not cookiefile:
        log.warning("Falling back to Selenium-extracted cookies for yt-dlp")
        cookiefile = _get_cookie_file_from_selenium()
    if not cookiefile:
        log.error("No valid cookie file available — downloads will likely fail")
        # We'll still try without cookies (will likely fail but let yt-dlp handle it)
        cookiefile = None

    ydl_opts_common = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(RAW_DIR / "%(title)s.%(ext)s"),
        "quiet": False,
        "no_warnings": False,
        "retries": 3,
        "fragment_retries": 3,
        "ignoreerrors": False,
    }

    # Pin the Netscape cookie file directly so yt-dlp always authenticates.
    # The path comes from _get_cookie_file_from_json() (or Selenium fallback).
    if cookiefile:
        ydl_opts_common["cookiefile"] = cookiefile
        log.info("yt-dlp will use cookie file: %s", cookiefile)

    # Add user-agent to mimic a real browser
    ydl_opts_common["http_headers"] = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    # Add duration filter if MAX_REEL_DURATION_S is set (as a callable).
    # yt-dlp expects: None = allow download, str = skip with reason.
    # Returning a bool raises "can only concatenate str (not 'bool') to str"
    # inside yt-dlp's _match_entry when it does '[download] ' + reason.
    if MAX_REEL_DURATION_S:
        def _duration_filter(info, *, limit=MAX_REEL_DURATION_S):
            dur = info.get("duration", 0) or 0
            if dur <= limit:
                return None  # allow download
            return f"Filtered: duration {dur}s > {limit}s"
        ydl_opts_common["match_filter"] = _duration_filter

    # Add download archive to prevent re-downloading
    if DOWNLOAD_ARCHIVE:
        ydl_opts_common["download_archive"] = str(DOWNLOAD_ARCHIVE)

    successes = []

    for r in reels:
        url = r["url"]
        tag = r["source_tag"]
        rid = url.rstrip("/").split("/")[-1]
        outtmpl = str(RAW_DIR / f"{tag}_{rid}.%(ext)s")

        success = False
        # Try with cookies first, then without cookies as fallback
        for attempt_name, extras in (
            ("with_cookies", {"cookiefile": cookiefile} if cookiefile else {}),
            ("no_auth", {}),
        ):
            if not extras.get("cookiefile") and attempt_name == "with_cookies":
                continue  # Skip if no cookie file

            try:
                opts = {**ydl_opts_common, "outtmpl": outtmpl, **extras}
                # Remove cookiefile from opts if we're trying no_auth
                if attempt_name == "no_auth":
                    opts.pop("cookiefile", None)

                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=True)

                # If info is None, the video is already in the archive
                if info is None:
                    log.info(f"SKIP [{attempt_name}] {url}: already in archive")
                    success = True
                    break  # We consider it a success and break out of the retry loop

                try:
                    # Calculate action score
                    score = _calculate_score(info)

                    # Get the downloaded file path from info dict
                    downloaded_path = info.get('_filename')
                    if not downloaded_path:
                        # Fallback: construct from outtmpl
                        downloaded_path = outtmpl.replace("%(ext)s", info.get("ext", "mp4"))
                except Exception as e:
                    log.error(f"Error processing info for {url}: {e}")
                    log.error(f"Info type: {type(info)}, info: {info}")
                    success = False
                    continue  # Try next attempt (no_auth or give up)

                log.info(f"OK [{attempt_name}] {url} (score: {score:.2f})")
                successes.append({
                    "url": url,
                    "path": downloaded_path,
                    "source_tag": tag,
                    "score": score
                })
                success = True
                break
            except TypeError as e:
                # TypeError is a code bug, not an auth failure.
                # Re-raise immediately so we don't waste time on a broken
                # no_auth fallback that masks the real issue.
                log.error(f"TypeError [{attempt_name}] {url}: {e}", exc_info=True)
                raise
            except Exception as e:
                log.warning(f"Download failed [{attempt_name}] {url}: {e}", exc_info=True)
                continue

        if not success:
            log.error(f"GIVEUP {url}")

    return successes


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    from ig_scraper import scrape_reels
    reels = scrape_reels()
    print(download_reels(reels))