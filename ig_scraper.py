"""
Instagram Reel scraper using Selenium + injected cookies.
Returns a list of dicts: {"url": "...", "source_tag": "..."}
"""
import json
import time
import random
import logging
import re
import os
from typing import List, Dict, Set

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

from config import IG_COOKIES_FILE, TARGET_REELS, ROOT
from state import load_used_reels

log = logging.getLogger("ig_scraper")

# URL patterns for Instagram - both /reel/ and /p/ can be reels
REEL_URL_PATTERN = re.compile(r"https://www.instagram.com/reel/[a-zA-Z0-9_-]+/")
POST_URL_PATTERN = re.compile(r"https://www.instagram.com/p/[a-zA-Z0-9_-]+/")


def normalize_url(url: str) -> str:
    """Removes common tracking/query parameters from Instagram URLs for deduping."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl()


def _inject_cookies(driver: webdriver.Chrome) -> None:
    """Inject Instagram cookies into the Selenium WebDriver session.
    Based on the working old script's add_instagram_cookies function.
    """
    if not IG_COOKIES_FILE.exists():
        log.warning("ig_cookies.json not found — scraping will hit login wall")
        return
    
    try:
        cookies = json.loads(IG_COOKIES_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        log.error(f"Failed to parse ig_cookies.json: {e}")
        return

    log.info(f"  Injecting {len(cookies)} cookies into the browser.")
    driver.get("https://www.instagram.com/")  # Navigate to Instagram first to set domain
    time.sleep(3)
    
    added_count = 0
    for cookie in cookies:
        # Convert expirationDate to expiry if needed
        if "expirationDate" in cookie:
            if isinstance(cookie["expirationDate"], (float, int)):
                cookie["expiry"] = int(cookie["expirationDate"])
            cookie.pop("expirationDate", None)
        
        # Ensure expiry is int
        if "expiry" in cookie:
            if isinstance(cookie["expiry"], (float, int)):
                cookie["expiry"] = int(cookie["expiry"])
            else:
                cookie.pop("expiry", None)

        try:
            # Ensure domain starts with '.' for correct matching by Selenium
            domain = cookie.get("domain", ".instagram.com")
            if not domain.startswith("."):
                domain = "." + domain
            
            # Build cookie dict for Selenium - minimal fields like old script
            selenium_cookie = {
                "name": cookie["name"],
                "value": cookie["value"],
                "domain": domain,
                "path": cookie.get("path", "/"),
            }
            if "expiry" in cookie:
                selenium_cookie["expiry"] = cookie["expiry"]
            if cookie.get("secure"):
                selenium_cookie["secure"] = True
            if cookie.get("httpOnly"):
                selenium_cookie["httpOnly"] = True
            ss = cookie.get("sameSite", "Lax")
            if ss not in ("Strict", "Lax", "None"):
                ss = "Lax"
            selenium_cookie["sameSite"] = ss
            
            driver.add_cookie(selenium_cookie)
            added_count += 1
        except Exception as e:
            log.debug(f"Could not add cookie {cookie.get('name', 'N/A')}: {e}")
    
    log.info(f"  Successfully added {added_count} out of {len(cookies)} cookies.")


def _check_login_wall(driver: webdriver.Chrome) -> bool:
    """
    Check if we're actually on a login wall.
    The word 'Login' appears in page source even when logged in (header nav).
    We check for actual login form elements instead.
    """
    try:
        # Check for login form - these only appear when NOT logged in
        login_forms = driver.find_elements(By.CSS_SELECTOR, 'form[action*="/accounts/login"]')
        if login_forms:
            return True
        
        # Check for "Log in" button in header (appears when not logged in)
        login_buttons = driver.find_elements(By.XPATH, "//a[contains(text(), 'Log in') or contains(text(), 'Log In')]")
        if login_buttons:
            return True
            
        # Check for signup form
        signup_forms = driver.find_elements(By.CSS_SELECTOR, 'form[action*="/accounts/emailsignup"]')
        if signup_forms:
            return True
        
        return False
    except Exception:
        return False


def scrape_reels(target: int = TARGET_REELS, scroll_per_tag: int = 5) -> List[Dict]:
    """
    Scrape reel URLs from Instagram hashtag pages.
    Accepts both /reel/ and /p/ URLs (modern IG uses /p/ for reels).
    """
    # FORCE_FRESH=1 bypasses the seen-store entirely (for debugging).
    force_fresh = os.environ.get("FORCE_FRESH", "0") == "1"

    used = set() if force_fresh else load_used_reels()
    if force_fresh:
        log.warning("FORCE_FRESH=1 — bypassing seen-store, returning raw candidates")
    else:
        log.info("Dedup key = full normalized URL (query/fragment stripped). "
                 "used_reels.json entries: %d", len(used))
        if used:
            sample = next(iter(used))
            log.info("Sample dedup key: %r", sample)

    found: Dict[str, Dict] = {}  # url -> meta

    # Chrome options - match the working old script (no headless)
    opts = Options()
    opts.add_argument("--no-sandbox")
    opts.add_argument("--no-first-run")
    opts.add_argument("--no-default-browser-check")
    opts.add_argument("--disable-features=Translate,InfiniteSessionRestore")
    opts.add_argument("--start-maximized")

    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()),
        options=opts
    )

    try:
        _inject_cookies(driver)
        
        # Navigate to home and refresh after cookie injection (like old script)
        driver.get("https://www.instagram.com/")
        time.sleep(5)

        # Hashtag pool (rotate each run) — deduplicated to avoid wasted requests.
        HASHTAGS = list(dict.fromkeys([
            "catclips", "catreels", "funnycats", "catshorts",
            "dailycat", "catsofinstagram", "kitten", "catmemes",
            "funnycat", "catlover", "cutecats",
        ]))
        random.shuffle(HASHTAGS)

        # Triple the scroll depth so IG loads more reels beyond the initial 72.
        scroll_per_tag = scroll_per_tag * 3

        for tag in HASHTAGS:
            if len(found) >= target:
                break

            log.info(f"Scraping #{tag} -> https://www.instagram.com/explore/tags/{tag}/")
            try:
                driver.get(f"https://www.instagram.com/explore/tags/{tag}/")
                time.sleep(random.uniform(5, 8))

                # Check for actual login wall (form-based, not just text)
                if _check_login_wall(driver):
                    log.warning(f"Login wall detected for #{tag}, skipping...")
                    continue

                candidate_urls = []

                # Initial scrape - find ALL anchor tags
                anchors = driver.find_elements(By.TAG_NAME, "a")
                for a in anchors:
                    href = a.get_attribute("href")
                    if not href:
                        continue
                    normalized_href = normalize_url(href)
                    # Accept both /reel/ and /p/ URLs
                    if (REEL_URL_PATTERN.fullmatch(href) or POST_URL_PATTERN.fullmatch(href)) \
                       and normalized_href not in used and normalized_href not in found:
                        candidate_urls.append(normalized_href)

                # Scroll down to load more (3x original depth)
                scroll_count = 0
                while len(candidate_urls) < target * 2 and scroll_count < scroll_per_tag:
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(random.uniform(3, 5))
                    scroll_count += 1

                    anchors = driver.find_elements(By.TAG_NAME, "a")
                    for a in anchors:
                        href = a.get_attribute("href")
                        if not href:
                            continue
                        normalized_href = normalize_url(href)
                        if (REEL_URL_PATTERN.fullmatch(href) or POST_URL_PATTERN.fullmatch(href)) \
                           and normalized_href not in used and normalized_href not in found:
                            candidate_urls.append(normalized_href)

                log.info(f"  #{tag}: {len(candidate_urls)} candidate URLs found")

                # Add all candidate URLs (both /reel/ and /p/) to found.
                # yt-dlp will filter out non-video posts at download time.
                for url in candidate_urls:
                    found[url] = {"url": url, "source_tag": tag}

                if len(found) >= target:
                    log.info(f"  Target of {target} reached, stopping scrape.")
                    break

            except Exception as e:
                log.warning(f"Error scraping #{tag}: {e}")
                continue

    finally:
        driver.quit()

    reels = list(found.values())[:target]
    log.info(f"Collected {len(reels)} fresh reel URLs.")
    return reels


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    print(scrape_reels())