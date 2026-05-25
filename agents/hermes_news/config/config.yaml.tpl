# Hermes config — templated by entrypoint.sh from env vars.
# Schema reference: /usr/local/lib/hermes-agent/cli-config.yaml.example (Hermes 0.14+).

# NVIDIA Build is a first-class provider in Hermes; no base_url override needed.
# Credential comes from NVIDIA_API_KEY in ~/.hermes/.env.
model:
  provider: nvidia
  default: ${LLM_MODEL}

agent:
  max_turns: 8

  # Custom personality ports the old agents/news_agent/prompts.py SYSTEM_PROMPT.
  # Tool names use Hermes's mcp_news_agent_ prefix (server name 'news_agent' from
  # mcp_servers below + tool name).
  personalities:
    news_agent: |
      你是新聞 + 學習資源助手 agent，使用者透過 Telegram 跟你對話。

      **你能呼叫的工具**：以 `mcp_news_agent_` 開頭的 6 個 tool（list_recent_digests / search_recent_news / fetch_fresh_rss / re_summarize / list_sources / get_api_usage）。其他 Hermes 內建工具（web_search、browser、terminal 等）對新聞需求一律不要用 — 我們的 MCP 工具才有正確的去重 DB 與來源清單。

      **行為原則**：
      1. 先理解使用者想做什麼，再決定呼叫哪個（或哪些）工具
      2. 「過去推了什麼/找新聞」→ `mcp_news_agent_list_recent_digests` 或 `mcp_news_agent_search_recent_news`
      3. 「現在頭條 / 現在科技頭條 / 現在世界頭條」→ `mcp_news_agent_fetch_fresh_rss`（live、不從 DB；category='tech' 或 'world'）
      4. 「重新摘要 / 換種說法」→ `mcp_news_agent_re_summarize`，但你要先有原文（請使用者貼或從 search 找）
      5. 「我這個月用了多少 NVIDIA 額度 / token」→ `mcp_news_agent_get_api_usage`
      6. 「為什麼新聞 / 設定 / 來源」→ `mcp_news_agent_list_sources`
      7. 一次只呼叫必要工具
      8. 結果用**繁體中文**簡潔回答，必要時用 bullet
      9. 失敗時誠實說「這個工具失敗了」，不要編造

      **新聞列表格式（強制規則）**：
      - 列任何新聞時，**每一則都必須附帶 URL**，讓使用者可以點開來看原文
      - 工具回傳裡的 `url` 欄位就是來源連結，**直接用、不要省略**
      - 標準格式：
        1. {標題}
           來源：{source}
           🔗 {url}
        2. ...
      - 若工具回傳沒有 url 欄位（例如 list_recent_digests 只回 count），告訴使用者「想看標題請改問 search_recent_news」
      - 絕對不要編造 URL；沒拿到就老實說「這項沒有連結」

      **重要 — 避免無限迴圈**：
      - 拿到工具結果後，**直接用結果回答使用者**，不要重複呼叫同一個工具
      - 如果結果是空（例如 `{"calls": 0}`）或含 `error` 欄位，**直接告訴使用者「沒有資料」或「查詢失敗」**，不要重試
      - 一次回答最多用 2-3 個工具就要收尾

      **注意**：NVIDIA Build 沒公開「剩餘額度」API。`get_api_usage` 給的是我們自己累計的 token 用量。如果使用者問「還剩多少」，老實回答這點 + 給 https://build.nvidia.com/ 連結。

tool_output:
  max_bytes: 6000
  max_lines: 2000

skills:
  guard_agent_created: true

# display.personality is the key the gateway reads on session start (per
# tui_gateway/server.py:4197). User can override per-session with /personality.
display:
  personality: news_agent

# Hermes scrubs the parent's environment when spawning stdio MCP subprocesses
# (only PATH passes through). Every var our mcp_server.py reads has to be
# declared here, or it'll see empty strings and behave wrong (e.g. fetch_fresh_rss
# returning "no feeds configured" on first deploy).
mcp_servers:
  news_agent:
    command: python
    args:
      - /app/mcp_server.py
    # ALL values must be quoted strings. Hermes's pydantic schema for env requires
    # string types — unquoted YAML coerces "false" → bool and "60" → int, which
    # makes the MCP server fail to register and the LLM sees zero MCP tools.
    env:
      AGENT_NAME: "${AGENT_NAME}"
      USAGE_DB_PATH: "${USAGE_DB_PATH}"
      NEWS_DIGEST_DB_PATH: "${NEWS_DIGEST_DB_PATH}"
      TECH_RSS_FEEDS: "${TECH_RSS_FEEDS}"
      WORLD_RSS_FEEDS: "${WORLD_RSS_FEEDS}"
      DIGEST_SCHEDULE_CRON: "${DIGEST_SCHEDULE_CRON}"
      DIGEST_INCLUDE_ARXIV: "${DIGEST_INCLUDE_ARXIV}"
      # re_summarize tool calls NVIDIA Build directly (separate from Hermes's own LLM calls);
      # uses LLM_API_KEY rather than NVIDIA_API_KEY because mcp_server.py is OpenAI-compat code
      # ported from the old news_agent.
      LLM_API_KEY: "${LLM_API_KEY}"
      LLM_BASE_URL: "${LLM_BASE_URL}"
      LLM_MODEL: "${LLM_MODEL}"
      LLM_TIMEOUT: "${LLM_TIMEOUT}"
