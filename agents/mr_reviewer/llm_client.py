import logging
import os
import time

import httpx

import usage_tracker

log = logging.getLogger("llm")
AGENT_NAME = os.environ.get("AGENT_NAME", "mr_reviewer")


class LLMClient:
    def __init__(self):
        self.api_key = os.environ["LLM_API_KEY"]
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model = os.environ["LLM_MODEL"]
        self.timeout = float(os.environ.get("LLM_TIMEOUT", "60"))

    def chat(self, system: str, user: str, max_tokens: int = 1500,
             temperature: float = 0.3, max_retries: int = 2) -> str:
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
        last_err = None
        for attempt in range(max_retries + 1):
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
