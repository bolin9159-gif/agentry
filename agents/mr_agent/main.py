"""Main entry: long-poll Telegram and dispatch messages to the agent loop."""
import logging
import os
import signal
import sys
import time

from dotenv import load_dotenv

import agent
import storage
import telegram_bot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("main")


HELP_TEXT = (
    "🤖 GitLab MR Agent (@<your-mr-bot>)\n\n"
    "用自然語言查 / 看 / 留言 你監聽的 repo 的 MR。\n\n"
    "📋 範例可以說：\n"
    "  • 列出 open 的 MR\n"
    "  • 看一下 MR 1 內容\n"
    "  • MR 1 改了什麼\n"
    "  • MR 1 有人留言嗎\n"
    "  • 在 MR 1 留 LGTM\n"
    "  • 看 task_goal.txt 內容\n"
    "  • 過去 7 天用多少 API token\n\n"
    "⌨️ Slash commands:\n"
    "  /help — 顯示這份說明\n"
    "  /reset — 清除對話記憶\n\n"
    "提示：回覆若顯示「(N steps, M tool calls)」代表 agent 自己呼叫了 M 個工具串接結果。"
)


BOT_COMMANDS = [
    {"command": "help",  "description": "顯示用法說明 + 範例"},
    {"command": "reset", "description": "清除對話記憶（重新開始）"},
]


def _owner_chat_id() -> int:
    raw = os.environ.get("AGENT_OWNER_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID", "0")
    try:
        return int(raw)
    except ValueError:
        return 0


def _truncate_for_telegram(text: str, limit: int = 3500) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…(truncated)"


def handle_message(message: dict):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    owner = _owner_chat_id()

    if chat_id != owner:
        log.warning("Ignoring non-owner chat: %s (text: %r)", chat_id, text[:60])
        return

    if not text:
        return

    # Quick commands
    if text in ("/start", "/help"):
        telegram_bot.send_message(chat_id, HELP_TEXT)
        return

    if text == "/reset":
        storage.clear_history(chat_id)
        telegram_bot.send_message(chat_id, "🗑 對話記憶清空。重新開始。")
        return

    # Run agent loop
    telegram_bot.send_chat_action(chat_id, "typing")
    storage.save_message(chat_id, "user", content=text)

    history = storage.get_recent_history(chat_id, max_messages=30)
    try:
        result = agent.run(history)
    except Exception as e:
        log.exception("Agent crashed: %s", e)
        telegram_bot.send_message(chat_id, f"⚠️ Agent 失敗：{type(e).__name__}: {e}")
        return

    # Persist all turns added during the run (assistant calls + tool results)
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
    iters = result["iterations"]
    if iters > 1:
        reply += f"\n\n_({iters} steps, {len(result.get('tool_trace', []))} tool calls)_"

    telegram_bot.send_message(chat_id, _truncate_for_telegram(reply))


_running = True


def _shutdown(signum, _frame):
    global _running
    log.info("Signal %s received, stopping...", signum)
    _running = False


def main():
    load_dotenv()
    storage.init_db()
    log.info("mr_agent starting. Owner chat_id=%s", _owner_chat_id())

    if telegram_bot.set_my_commands(BOT_COMMANDS):
        log.info("Registered bot commands menu")

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT,  _shutdown)

    offset = storage.get_offset()
    log.info("Resuming Telegram offset from %s", offset)

    while _running:
        try:
            updates = telegram_bot.get_updates(offset + 1, timeout=25)
            for upd in updates:
                update_id = upd["update_id"]
                msg = upd.get("message")
                if msg:
                    try:
                        handle_message(msg)
                    except Exception as e:
                        log.exception("handle_message crashed: %s", e)
                offset = max(offset, update_id)
                storage.set_offset(offset)
        except Exception as e:
            log.warning("Polling exception, backoff 5s: %s", e)
            time.sleep(5)

    log.info("Bye.")


if __name__ == "__main__":
    main()
