"""
Telegram bot notifier — optional, non-blocking.
Enhanced with status reports and on-demand execution via /run_single_upload command.
"""
import json
import logging
import threading
import time
import urllib.request
from pathlib import Path
from config import TELEGRAM_JSON
from state import load_stats

log = logging.getLogger("telegram")


def _load_creds() -> tuple[str, str] | None:
    if not TELEGRAM_JSON.exists():
        return None
    try:
        d = json.loads(TELEGRAM_JSON.read_text(encoding="utf-8"))
        return d["bot_token"], d["chat_id"]
    except Exception as e:
        log.warning(f"Could not load telegram.json: {e}")
        return None


def _api_request(method: str, data: dict = None, timeout: int = 15) -> dict | None:
    """Make a Telegram Bot API request."""
    creds = _load_creds()
    if not creds:
        return None
    token, _ = creds
    url = f"https://api.telegram.org/bot{token}/{method}"
    
    if data:
        req_data = json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    else:
        req_data = None
        headers = {}
    
    req = urllib.request.Request(url, data=req_data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log.debug(f"Telegram API {method} failed: {e}")
        return None


def send(text: str) -> None:
    """Send a message to the configured Telegram chat. Non-blocking, failures logged only."""
    creds = _load_creds()
    if not creds:
        return
    _api_request("sendMessage", {
        "chat_id": creds[1],
        "text": text[:4096],
        "parse_mode": "Markdown"
    })


def send_status_report(stats: dict = None) -> None:
    """Format and send pipeline stats as a readable Telegram message."""
    if stats is None:
        stats = load_stats()
    
    uploads = stats.get("uploads", 0)
    last_run = stats.get("last_run", "Never")
    errors = stats.get("errors", [])
    
    # Calculate success rate (simplified)
    total_runs = uploads + len(errors)
    success_rate = (uploads / total_runs * 100) if total_runs > 0 else 0
    
    msg = (
        f"📊 *YouTube Shorts Pipeline Status Report*\n\n"
        f"✅ Total Uploads: *{uploads}*\n"
        f"🕐 Last Run: `{last_run}`\n"
        f"📈 Success Rate: *{success_rate:.1f}%*\n"
        f"❌ Recent Errors: *{len(errors)}*"
    )
    
    if errors:
        msg += "\n\n*Recent Errors:*\n"
        for err in errors[-3:]:
            # err can be a dict {"time":..., "error":..., "traceback":...} or a string
            err_str = err.get("error", str(err)) if isinstance(err, dict) else str(err)
            msg += f"• `{err_str[:100]}`\n"
    
    send(msg)


_listener_thread = None
_listener_running = False


def _telegram_listener_worker():
    """Background worker that long-polls for /run_single_upload command."""
    global _listener_running
    _listener_running = True
    offset = 0
    
    # Import here to avoid circular dependency
    from run_pipeline import main as run_pipeline_main
    
    log.info("Telegram listener started, waiting for /run_single_upload...")
    
    while _listener_running:
        try:
            # Get updates with long polling (30s timeout)
            result = _api_request("getUpdates", {
                "offset": offset,
                "timeout": 30,
                "allowed_updates": ["message"]
            })
            
            if result and result.get("ok"):
                for update in result.get("result", []):
                    offset = update["update_id"] + 1
                    
                    message = update.get("message", {})
                    text = message.get("text", "").strip()
                    chat_id = message.get("chat", {}).get("id")
                    
                    # Verify chat_id matches our configured chat
                    creds = _load_creds()
                    if creds and str(chat_id) == str(creds[1]):
                        if text == "/run_single_upload":
                            log.info("Received /run_single_upload command via Telegram")
                            send("Manual pipeline trigger received! Starting...")
                            
                            # Run pipeline in a separate thread
                            def run_and_report():
                                try:
                                    result = run_pipeline_main()
                                    if result == 0:
                                        send("Manual pipeline run completed successfully!")
                                    else:
                                        send(f"Manual pipeline run finished with exit code {result}")
                                except Exception as e:
                                    send(f"Manual pipeline crashed: {e}")
                            
                            threading.Thread(target=run_and_report, daemon=True).start()
                            
        except Exception as e:
            log.warning(f"Telegram listener error: {e}")
            time.sleep(5)
    
    log.info("Telegram listener stopped")


def start_telegram_listener() -> threading.Thread:
    """Start the Telegram long-polling listener in a background thread."""
    global _listener_thread, _listener_running
    
    if _listener_thread and _listener_thread.is_alive():
        log.warning("Telegram listener already running")
        return _listener_thread
    
    if not _load_creds():
        log.warning("Telegram credentials not configured, listener not started")
        return None
    
    _listener_thread = threading.Thread(target=_telegram_listener_worker, daemon=True, name="TelegramListener")
    _listener_thread.start()
    return _listener_thread


def stop_telegram_listener():
    """Stop the Telegram listener."""
    global _listener_running
    _listener_running = False
    if _listener_thread:
        _listener_thread.join(timeout=5)


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    
    if len(sys.argv) > 1 and sys.argv[1] == "listen":
        start_telegram_listener()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            stop_telegram_listener()
    else:
        send(sys.argv[1] if len(sys.argv) > 1 else "test from pipeline")