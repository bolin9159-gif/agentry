import logging
import os
import signal
import time

from dotenv import load_dotenv

import agent
import storage
import telegram_bot
import usage_tracker

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s | %(message)s")
log = logging.getLogger("main")


HELP_TEXT = (
    "📰 News + 用量查詢 Agent (@<your-news-bot>)\n\n"
    "用自然語言查新聞、查 API 用量、重新摘要文章。\n\n"
    "📋 範例可以說：\n"
    "  • 過去 7 天推了什麼新聞\n"
    "  • 有關 AI 的新聞\n"
    "  • 現在科技頭條\n"
    "  • 現在世界頭條\n"
    "  • 列出新聞來源\n"
    "  • 我這個月用多少 token\n"
    "  • 重新摘要這篇... (然後貼 標題+內文)\n\n"
    "⌨️ Slash commands:\n"
    "  /help — 顯示這份說明\n"
    "  /reset — 清除對話記憶（重新開始）\n\n"
    "新聞來源：HN + The Verge（科技） / BBC + Guardian World（世界）"
)


BOT_COMMANDS = [
    {"command": "help",  "description": "顯示用法說明 + 範例"},
    {"command": "reset", "description": "清除對話記憶（重新開始）"},
]


def _owner() -> int:
    return int(os.environ.get("AGENT_OWNER_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID", "0") or 0)


def _truncate(text: str, limit: int = 3500) -> str:
    return text if len(text) <= limit else text[:limit] + "\n…(truncated)"


def handle_message(message: dict):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()

    if chat_id != _owner():
        log.warning("Non-owner chat ignored: %s text=%r", chat_id, text[:50])
        return
    if not text:
        return

    if text in ("/start", "/help"):
        telegram_bot.send_message(chat_id, HELP_TEXT)
        return

    if text == "/reset":
        storage.clear_history(chat_id)
        telegram_bot.send_message(chat_id, "🗑 對話清空。")
        return

    telegram_bot.send_chat_action(chat_id, "typing")
    storage.save_message(chat_id, "user", content=text)

    try:
        result = agent.run(storage.get_recent_history(chat_id, max_messages=30))
    except Exception as e:
        log.exception("agent crash: %s", e)
        telegram_bot.send_message(chat_id, f"⚠️ Agent 失敗：{type(e).__name__}: {e}")
        return

    for turn in result.get("assistant_turns", []):
        role = turn.get("role")
        if role == "assistant":
            storage.save_message(chat_id, "assistant",
                                 content=turn.get("content"),
                                 tool_calls=turn.get("tool_calls"))
        elif role == "tool":
            storage.save_message(chat_id, "tool",
                                 content=turn.get("content"),
                                 tool_call_id=turn.get("tool_call_id"))

    reply = result["content"]
    if result["iterations"] > 1:
        reply += f"\n\n_({result['iterations']} steps, {len(result.get('tool_trace', []))} tool calls)_"
    telegram_bot.send_message(chat_id, _truncate(reply))


_running = True


def _shutdown(signum, _frame):
    global _running
    log.info("Signal %s, stopping...", signum)
    _running = False


def main():
    load_dotenv()
    usage_tracker.init()
    storage.init_db()
    log.info("news_agent up. Owner=%s", _owner())

    if telegram_bot.set_my_commands(BOT_COMMANDS):
        log.info("Registered bot commands menu")

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT,  _shutdown)

    offset = storage.get_offset()
    while _running:
        try:
            for upd in telegram_bot.get_updates(offset + 1, timeout=25):
                update_id = upd["update_id"]
                msg = upd.get("message")
                if msg:
                    try:
                        handle_message(msg)
                    except Exception as e:
                        log.exception("handle_message crash: %s", e)
                offset = max(offset, update_id)
                storage.set_offset(offset)
        except Exception as e:
            log.warning("polling exception: %s; backoff 5s", e)
            time.sleep(5)

    log.info("Bye.")


if __name__ == "__main__":
    main()
