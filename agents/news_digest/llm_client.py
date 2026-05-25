import logging
import os
import time

import httpx

import usage_tracker

log = logging.getLogger("llm")
AGENT_NAME = os.environ.get("AGENT_NAME", "news_digest")


class LLMClient:
    def __init__(self):
        self.api_key = os.environ["LLM_API_KEY"]
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model = os.environ["LLM_MODEL"]
        self.timeout = float(os.environ.get("LLM_TIMEOUT", "60"))

    def chat(self, system: str, user: str, max_tokens: int = 200, temperature: float = 0.3) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        t0 = time.time()
        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers, json=payload, timeout=self.timeout,
            )
            r.raise_for_status()
            data = r.json()
            usage_tracker.log_call(
                agent=AGENT_NAME, model=self.model,
                usage=data.get("usage"),
                duration_ms=int((time.time() - t0) * 1000),
                succeeded=True,
            )
            return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            usage_tracker.log_call(
                agent=AGENT_NAME, model=self.model, usage=None,
                duration_ms=int((time.time() - t0) * 1000),
                succeeded=False, error=f"{type(e).__name__}: {e}",
            )
            raise
