"""ReAct agent loop for the in-page English tutor chat widget."""
import json
import logging
import os

import chat_prompts
import chat_tools
import db
from llm_client import LLMClient
from chat_tool_specs import TOOL_SPECS

log = logging.getLogger("chat_agent")

MAX_ITERATIONS  = int(os.environ.get("CHAT_MAX_ITERATIONS", "6"))
TOOL_RESULT_MAX = int(os.environ.get("CHAT_TOOL_RESULT_MAX_CHARS", "5000"))
HISTORY_LIMIT   = int(os.environ.get("CHAT_HISTORY_LIMIT", "20"))


def _call_sig(tool_calls):
    return tuple(sorted(
        (tc.get("function", {}).get("name", ""),
         tc.get("function", {}).get("arguments", ""))
        for tc in tool_calls
    ))


def run(user_message: str) -> dict:
    """Process one user message. Persists to DB. Returns {reply, iterations}."""
    # Short-circuit: /help returns canned text, no LLM call
    if user_message.strip().lower() in ("/help", "help"):
        db.add_chat_message("user", content=user_message)
        db.add_chat_message("assistant", content=chat_prompts.HELP_TEXT)
        return {"reply": chat_prompts.HELP_TEXT, "iterations": 0}

    db.add_chat_message("user", content=user_message)

    history = db.get_chat_history(limit=HISTORY_LIMIT)
    messages = [{"role": "system", "content": chat_prompts.SYSTEM_PROMPT}, *history]

    llm = LLMClient()
    last_sig = None

    for i in range(MAX_ITERATIONS):
        resp = llm.chat_react(messages, tools=TOOL_SPECS, max_tokens=1000, temperature=0.3)

        # Append assistant turn (with possible tool_calls)
        assistant_turn = {"role": "assistant", "content": resp.content or None}
        if resp.tool_calls:
            assistant_turn["tool_calls"] = resp.tool_calls
        messages.append(assistant_turn)
        db.add_chat_message(
            "assistant",
            content=resp.content,
            tool_calls=resp.tool_calls if resp.tool_calls else None,
        )

        if not resp.tool_calls:
            return {"reply": resp.content or "(empty)", "iterations": i + 1}

        sig = _call_sig(resp.tool_calls)
        if sig == last_sig:
            log.warning("Repeat tool call detected; forcing final answer")
            final = llm.chat_react(messages, tools=None, max_tokens=500, temperature=0.3)
            db.add_chat_message("assistant", content=final.content)
            return {
                "reply": final.content or "(重複呼叫工具但拿不出結論，請改問法)",
                "iterations": i + 2,
            }
        last_sig = sig

        for tc in resp.tool_calls:
            name = tc.get("function", {}).get("name", "")
            args_raw = tc.get("function", {}).get("arguments", "{}")
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
            except json.JSONDecodeError:
                args = {}
            log.info("Tool: %s(%s)", name, args)
            result = chat_tools.execute(name, args)
            result_json = json.dumps(result, ensure_ascii=False, default=str)
            if len(result_json) > TOOL_RESULT_MAX:
                result_json = result_json[:TOOL_RESULT_MAX] + ' ..."truncated":true}'
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "content": result_json,
            })
            db.add_chat_message(
                "tool", content=result_json, tool_call_id=tc.get("id", "")
            )

    return {"reply": "⚠️ 超過最大迭代次數，請改問法。", "iterations": MAX_ITERATIONS}
