import logging
import os
import time

import httpx

log = logging.getLogger("telegram")

API = "https://api.telegram.org"
MAX_LEN = 4000  # Telegram hard limit is 4096; leave headroom


class TelegramSender:
    def __init__(self):
        # Prefer dedicated news bot token; fall back to shared notifications bot.
        self.token = (
            os.environ.get("NEWS_DIGEST_TELEGRAM_TOKEN")
            or os.environ["TELEGRAM_BOT_TOKEN"]
        )
        self.chat_id = os.environ["TELEGRAM_CHAT_ID"]

    def send(self, text: str):
        for chunk in _split(text, MAX_LEN):
            self._send_one(chunk)
            time.sleep(0.3)

    def _send_one(self, text: str):
        url = f"{API}/bot{self.token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        r = httpx.post(url, json=payload, timeout=20)
        if r.status_code != 200:
            log.error("Telegram send failed (%s): %s", r.status_code, r.text)
            r.raise_for_status()


def _split(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    lines = text.split("\n")
    chunks: list[str] = []
    buf = ""
    for line in lines:
        if len(buf) + len(line) + 1 > limit:
            if buf:
                chunks.append(buf)
            if len(line) > limit:
                # single line too long: hard wrap
                for i in range(0, len(line), limit):
                    chunks.append(line[i:i + limit])
                buf = ""
            else:
                buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        chunks.append(buf)
    return chunks
