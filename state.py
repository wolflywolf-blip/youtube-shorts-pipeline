"""
State persistence layer — JSON files in state/.
"""
import json
import hashlib
from pathlib import Path
from config import STATE_DIR, USED_REELS_FILE, STATS_FILE, USED_TITLES_JSON, UPLOAD_HISTORY_JSON

def _load(path: Path, default):
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def _save(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def load_used_reels() -> set[str]:
    return set(_load(USED_REELS_FILE, []))

def save_used_reels(urls: set[str]):
    _save(USED_REELS_FILE, sorted(urls))

def load_used_titles() -> set[str]:
    return set(_load(USED_TITLES_JSON, []))

def save_used_titles(titles: set[str]):
    _save(USED_TITLES_JSON, sorted(titles))

def load_upload_history() -> list:
    return _load(UPLOAD_HISTORY_JSON, [])

def save_upload_history(history: list):
    _save(UPLOAD_HISTORY_JSON, history)

def load_stats() -> dict:
    return _load(STATS_FILE, {"uploads": 0, "last_run": None, "errors": []})

def save_stats(stats: dict):
    _save(STATS_FILE, stats)

def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    """SHA-256 hash of file (first 1 MB for speed)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()

# Clip hashes for deduplication within the edited clips pipeline
CLIP_HASHES_FILE = STATE_DIR / "clip_hashes.json"

def load_clip_hashes() -> set[str]:
    return set(_load(CLIP_HASHES_FILE, []))

def save_clip_hashes(hashes: set[str]):
    _save(CLIP_HASHES_FILE, sorted(hashes))