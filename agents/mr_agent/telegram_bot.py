"""Minimal Telegram bot client using long polling."""
import logging
import os

import httpx

log = logging.getLogger("telegram")

API = "https://api.telegram.org"
MSG_MAX_LEN = 3800   # leave headroom under 4096 hard limit


def _token() -> str:
    return os.environ["AGENT_TELEGRAM_BOT_TOKEN"]


def send_message(chat_id: int, text: str, parse_mode: str | None = None) -> dict:
    """Send a message (auto-splits if too long). Returns last response JSON."""
    chunks = _split_text(text, MSG_MAX_LEN)
    last: dict = {}
    for chunk in chunks:
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        try:
            r = httpx.post(f"{API}/bot{_token()}/sendMessage", json=payload, timeout=15)
            if r.status_code != 200:
                log.error("sendMessage failed %s: %s", r.status_code, r.text[:300])
            last = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        except Exception as e:
            log.warning("send_message exception: %s", e)
    return last


def send_chat_action(chat_id: int, action: str = "typing") -> None:
    try:
        httpx.post(f"{API}/bot{_token()}/sendChatAction",
                   json={"chat_id": chat_id, "action": action}, timeout=10)
    except Exception:
        pass


def set_my_commands(commands: list[dict]) -> bool:
    """Register slash-command menu in Telegram UI (the '/' button suggestions)."""
    try:
        r = httpx.post(f"{API}/bot{_token()}/setMyCommands",
                       json={"commands": commands}, timeout=10)
        if r.status_code != 200:
            log.error("setMyCommands failed %s: %s", r.status_code, r.text[:200])
            return False
        return True
    except Exception as e:
        log.warning("setMyCommands exception: %s", e)
        return False


def get_updates(offset: int, timeout: int = 30) -> list[dict]:
    """Long-poll for updates."""
    params = {"offset": offset, "timeout": timeout, "allowed_updates": ["message"]}
    r = httpx.get(f"{API}/bot{_token()}/getUpdates", params=params, timeout=timeout + 10)
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"):
        log.warning("getUpdates not ok: %s", data)
        return []
    return data.get("result", []) or []


def _split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    buf = ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > limit:
            if buf:
                out.append(buf)
                buf = ""
            while len(line) > limit:
                out.append(line[:limit])
                line = line[limit:]
            buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        out.append(buf)
    return out
