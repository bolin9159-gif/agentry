import logging
import os

import httpx

log = logging.getLogger("telegram")


def send(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat  = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.info("Telegram not configured, skipping send")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        r = httpx.post(url, json={
            "chat_id": chat,
            "text": text,
            "disable_web_page_preview": False,
        }, timeout=15)
        if r.status_code != 200:
            log.error("Telegram failed (%s): %s", r.status_code, r.text[:200])
            return False
        return True
    except Exception as e:
        log.warning("Telegram exception: %s", e)
        return False
