import logging
import os
import time

import httpx

import usage_tracker

log = logging.getLogger("llm")
AGENT_NAME = os.environ.get("AGENT_NAME", "english_learner")


class ChatResponse:
    __slots__ = ("content", "tool_calls", "raw_message")

    def __init__(self, content, tool_calls, raw_message):
        self.content     = content or ""
        self.tool_calls  = tool_calls or []
        self.raw_message = raw_message


class LLMClient:
    def __init__(self):
        self.api_key  = os.environ["LLM_API_KEY"]
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model    = os.environ["LLM_MODEL"]
        self.timeout  = float(os.environ.get("LLM_TIMEOUT", "60"))

    def chat(self, system: str, user: str, max_tokens: int = 1500, temperature: float = 0.7) -> str:
        """Simple single-turn chat — used by lesson_generator."""
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        return self._call(payload)["content"]

    def chat_react(self, messages: list, tools: list | None = None,
                   max_tokens: int = 1000, temperature: float = 0.3,
                   max_retries: int = 2) -> ChatResponse:
        """Multi-turn chat with optional tool calls — used by chat_agent."""
        payload = {"model": self.model, "messages": messages,
                   "max_tokens": max_tokens, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        result = self._call(payload, max_retries=max_retries, return_full=True)
        return ChatResponse(
            content=result.get("content"),
            tool_calls=result.get("tool_calls", []),
            raw_message=result.get("raw"),
        )

    def _call(self, payload: dict, max_retries: int = 2, return_full: bool = False):
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_err = None
        for attempt in range(max_retries + 1):
            t0 = time.time()
            try:
                r = httpx.post(f"{self.base_url}/chat/completions",
                               headers=headers, json=payload, timeout=self.timeout)
                r.raise_for_status()
                data = r.json()
                msg  = data["choices"][0]["message"]
                usage_tracker.log_call(
                    agent=AGENT_NAME, model=self.model,
                    usage=data.get("usage"),
                    duration_ms=int((time.time() - t0) * 1000),
                    succeeded=True,
                )
                if return_full:
                    return {
                        "content":    (msg.get("content") or "").strip(),
                        "tool_calls": msg.get("tool_calls", []) or [],
                        "raw":        msg,
                    }
                return {"content": (msg.get("content") or "").strip()}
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
