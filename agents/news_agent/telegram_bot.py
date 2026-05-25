import logging
import os

import httpx

log = logging.getLogger("telegram")
API = "https://api.telegram.org"
MSG_MAX_LEN = 3800


def _token() -> str:
    return os.environ["NEWS_AGENT_TELEGRAM_BOT_TOKEN"]


def send_message(chat_id, text, parse_mode=None):
    chunks = _split(text, MSG_MAX_LEN)
    last = {}
    for chunk in chunks:
        p = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True}
        if parse_mode: p["parse_mode"] = parse_mode
        try:
            r = httpx.post(f"{API}/bot{_token()}/sendMessage", json=p, timeout=15)
            if r.status_code != 200:
                log.error("send failed %s: %s", r.status_code, r.text[:300])
            last = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        except Exception as e:
            log.warning("send exception: %s", e)
    return last


def send_chat_action(chat_id, action="typing"):
    try:
        httpx.post(f"{API}/bot{_token()}/sendChatAction",
                   json={"chat_id": chat_id, "action": action}, timeout=10)
    except Exception:
        pass


def set_my_commands(commands):
    """Register slash-command menu in Telegram UI."""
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


def get_updates(offset, timeout=30):
    params = {"offset": offset, "timeout": timeout, "allowed_updates": ["message"]}
    r = httpx.get(f"{API}/bot{_token()}/getUpdates", params=params, timeout=timeout + 10)
    r.raise_for_status()
    d = r.json()
    if not d.get("ok"):
        return []
    return d.get("result", []) or []


def _split(text, limit):
    if len(text) <= limit:
        return [text]
    out, buf = [], ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > limit:
            if buf: out.append(buf); buf = ""
            while len(line) > limit:
                out.append(line[:limit]); line = line[limit:]
            buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf: out.append(buf)
    return out
