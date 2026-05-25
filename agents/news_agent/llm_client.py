import logging
import os
import time

import httpx

import usage_tracker

log = logging.getLogger("llm")

AGENT_NAME = os.environ.get("AGENT_NAME", "news_agent")


class ChatResponse:
    __slots__ = ("content", "tool_calls", "raw_message", "usage")

    def __init__(self, content, tool_calls, raw_message, usage):
        self.content     = content or ""
        self.tool_calls  = tool_calls or []
        self.raw_message = raw_message
        self.usage       = usage or {}


class LLMClient:
    def __init__(self):
        self.api_key  = os.environ["LLM_API_KEY"]
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model    = os.environ["LLM_MODEL"]
        self.timeout  = float(os.environ.get("LLM_TIMEOUT", "60"))

    def chat(self, messages, tools=None, max_tokens=1200, temperature=0.2, max_retries=2):
        payload = {"model": self.model, "messages": messages,
                   "max_tokens": max_tokens, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}

        last_err = None
        for attempt in range(max_retries + 1):
            t0 = time.time()
            try:
                r = httpx.post(f"{self.base_url}/chat/completions",
                               headers=headers, json=payload, timeout=self.timeout)
                r.raise_for_status()
                data = r.json()
                msg  = data["choices"][0]["message"]
                usage_dict = data.get("usage") or {}
                usage_tracker.log_call(
                    agent=AGENT_NAME, model=self.model,
                    usage=usage_dict,
                    duration_ms=int((time.time() - t0) * 1000),
                    succeeded=True,
                )
                return ChatResponse(
                    content=msg.get("content"),
                    tool_calls=msg.get("tool_calls", []) or [],
                    raw_message=msg,
                    usage=usage_dict,
                )
            except Exception as e:
                last_err = e
                usage_tracker.log_call(
                    agent=AGENT_NAME, model=self.model, usage=None,
                    duration_ms=int((time.time() - t0) * 1000),
                    succeeded=False, error=f"{type(e).__name__}: {e}",
                )
                log.warning("LLM attempt %d/%d failed: %s", attempt + 1, max_retries + 1, e)
                if attempt < max_retries:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"LLM failed after retries: {last_err}")
