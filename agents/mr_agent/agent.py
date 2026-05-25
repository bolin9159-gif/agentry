"""Core agent loop: feed messages to LLM, dispatch tool calls, iterate."""
import json
import logging
import os

import prompts
import tools
from llm_client import LLMClient
from tool_specs import TOOL_SPECS

log = logging.getLogger("agent")

MAX_ITERATIONS  = int(os.environ.get("AGENT_MAX_ITERATIONS", "8"))
TOOL_RESULT_MAX = int(os.environ.get("AGENT_TOOL_RESULT_MAX_CHARS", "6000"))


def _call_sig(tool_calls):
    return tuple(sorted(
        (tc.get("function", {}).get("name", ""),
         tc.get("function", {}).get("arguments", ""))
        for tc in tool_calls
    ))


def run(chat_history: list[dict]) -> dict:
    messages: list[dict] = [{"role": "system", "content": prompts.SYSTEM_PROMPT}, *chat_history]
    llm = LLMClient()
    tool_trace: list[dict] = []
    start_len = len(messages)
    last_sig = None

    for i in range(MAX_ITERATIONS):
        resp = llm.chat(messages, tools=TOOL_SPECS, max_tokens=1200, temperature=0.2)

        assistant_turn = {"role": "assistant", "content": resp.content or None}
        if resp.tool_calls:
            assistant_turn["tool_calls"] = resp.tool_calls
        messages.append(assistant_turn)

        if not resp.tool_calls:
            log.info("Agent finished after %d iterations", i + 1)
            return {"content": resp.content or "(empty response)",
                    "iterations": i + 1, "tool_trace": tool_trace,
                    "assistant_turns": messages[start_len:]}

        sig = _call_sig(resp.tool_calls)
        if sig == last_sig:
            log.warning("Repeat tool call detected on iter %d; forcing final answer", i + 1)
            final = llm.chat(messages, tools=None, max_tokens=600, temperature=0.3)
            messages.append({"role": "assistant", "content": final.content or ""})
            return {
                "content": final.content or "(LLM 重複呼叫工具但拿不出結論，請改問法或 /reset)",
                "iterations": i + 2, "tool_trace": tool_trace,
                "assistant_turns": messages[start_len:],
            }
        last_sig = sig

        for tc in resp.tool_calls:
            name = tc.get("function", {}).get("name", "")
            args_raw = tc.get("function", {}).get("arguments", "{}")
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
            except json.JSONDecodeError:
                args = {}
            log.info("Tool call: %s(%s)", name, args)
            result = tools.execute(name, args)
            result_json = json.dumps(result, ensure_ascii=False, default=str)
            if len(result_json) > TOOL_RESULT_MAX:
                result_json = result_json[:TOOL_RESULT_MAX] + ' ..."truncated":true}'
            tool_trace.append({"name": name, "args": args, "result_preview": result_json[:300]})
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "content": result_json,
            })

    log.warning("Agent hit MAX_ITERATIONS")
    return {"content": "⚠️ 超過最大迭代次數，停下來避免亂跑。請重新問。",
            "iterations": MAX_ITERATIONS, "tool_trace": tool_trace,
            "assistant_turns": messages[start_len:]}
