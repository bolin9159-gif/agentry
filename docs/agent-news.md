# News stack：`news_digest`（弱）+ `news_agent`（強）

> 本專案的「新聞」相關功能由**兩個 agent 協作**：
> - **`news_digest`**（弱 agent）：每天 07:00 自動抓 RSS / arXiv，LLM 摘要、推 Telegram
> - **`news_agent`**（強 agent）：對話式，使用者在 Telegram 問問題，LLM 決定要叫哪個工具
>
> 兩者共用同一個 Telegram bot（@<your-news-bot>）。news_digest 主動推、news_agent 被動回。

---

## 0. 兩個 agent 一覽

| | `news_digest` | `news_agent` |
|---|---|---|
| 形態 | 純背景 worker | 長輪詢對話 bot |
| 觸發 | cron `0 7 * * *` Asia/Taipei | 你在 Telegram 講話 |
| LLM 角色 | 內容生成器（被動寫摘要） | 決策者（自選 6 個工具） |
| 對外介面 | 無（純 outbound Telegram） | 無 web；只 Telegram 對話 |
| DB | `/data/digest.db`（sent_items） | `/data/agent.db`（conversation history）+ 讀 digest.db (RO) |
| 容器 RAM | ~11 MB idle | ~24 MB idle |
| Agent 強度 | 30% | 75% |
| 部署位置 | `agents/news_digest/` | `agents/news_agent/` |

```
Cron 07:00 ─► news_digest ─► RSS → LLM → Telegram (@<your-news-bot>)
                  │                                    ↑
                  │ writes digest.db                   │
                  ▼                                    │
            news_digest_data ─── RO mount ─►  news_agent ◄── 你的 Telegram 訊息
                                                LLM + 6 tools
```

---

## 1. `news_digest`（弱 agent）

### 1.1 用途
每天定時把全網新聞摘要 30 秒可讀的 Telegram 訊息。

| 解決 | 怎麼解 |
|---|---|
| 不想點 N 個網站 | 集中抓 |
| 英文新聞看太慢 | LLM 中文摘要 |
| 標題殺 / 廣告 | LLM 回 `SKIP` 過濾 |
| 重複看過的 | DB 用 `item_id`（SHA1 of source+URL）去重 |
| 同主題不同來源重複 | Jaccard 標題相似度 ≥ 0.6 跨來源去重 |

### 1.2 程式結構
```
agents/news_digest/
├── Dockerfile             # python:3.12-slim + TZ=Asia/Taipei
├── requirements.txt       # httpx, feedparser, apscheduler, python-dotenv
├── main.py                # BlockingScheduler + run_digest + daily_usage_report
├── sources.py             # fetch_rss / fetch_arxiv / fetch_category
├── llm_client.py          # NVIDIA Build + 用量追蹤
├── prompts.py             # SUMMARIZE_SYSTEM + USER_TEMPLATE
├── telegram_sender.py     # POST /sendMessage（吃 NEWS_DIGEST_TELEGRAM_TOKEN 優先）
├── storage.py             # SQLite sent_items
└── usage_tracker.py       # 共用 API 用量記錄
```

### 1.3 函式索引

| 檔案 | 函式 | 作用 |
|---|---|---|
| `main.py` | `main()` | 入口、初始化、開排程 |
| | `run_digest()` | 抓取 → 去重 → 選擇 → LLM 摘要 → 推 Telegram |
| | `daily_usage_report()` | 07:05 cron：推 API 用量到 Telegram |
| | `dedup_by_title(items, threshold)` | Jaccard 標題去重 |
| | `select_diverse_top(items, n)` | 跨來源 round-robin 選 N 個 |
| | `_format_digest(summaries)` | 組成 Telegram 訊息 |
| | `_title_similar(a, b, threshold)` | Jaccard 相似度 |
| `sources.py` | `fetch_rss(url, category, max_items)` | feedparser 解析 RSS |
| | `fetch_arxiv(query, max_items)` | arXiv API + Atom 解析 |
| | `fetch_category(urls, category, max_per_source)` | 合併多來源 |
| `llm_client.py` | `LLMClient.chat(system, user, max_tokens, temperature)` | NVIDIA Build + 寫 usage |
| `storage.py` | `init_db()` / `is_sent(item_id)` / `mark_sent(...)` / `count_sent()` | SQLite 操作 |
| `telegram_sender.py` | `TelegramSender.send(text)` | 推 Telegram（自動切 4096） |
| `prompts.py` | `SUMMARIZE_SYSTEM` / `SUMMARIZE_USER_TEMPLATE` | 常數 |

### 1.4 LLM 呼叫
- 端點：`https://integrate.api.nvidia.com/v1/chat/completions`
- 模型：`meta/llama-3.3-70b-instruct`
- temperature 0.3（穩定摘要）
- 每篇文章 1 次呼叫、約 500 tokens / 篇

### 1.5 排程
```python
scheduler = BlockingScheduler(timezone="Asia/Taipei")
scheduler.add_job(run_digest,           CronTrigger.from_crontab("0 7 * * *"))
scheduler.add_job(daily_usage_report,   CronTrigger.from_crontab("5 7 * * *"))
```

時間軸（Asia/Taipei）：
- **07:00** — 抓 → 摘要 → Telegram 推「📰 每日摘要」
- **07:05** — 推「📊 過去 7 天 API 用量」

### 1.6 設定（`.env`）
| 變數 | 預設 | 用途 |
|---|---|---|
| `TECH_RSS_FEEDS` | HN + Verge | 科技類 RSS |
| `WORLD_RSS_FEEDS` | BBC + Guardian | 世界類 RSS |
| `DIGEST_MAX_TECH` / `DIGEST_MAX_WORLD` | 3 / 3 | 每類上限 |
| `DIGEST_INCLUDE_ARXIV` | false | arXiv toggle |
| `DIGEST_DEDUP_THRESHOLD` | 0.6 | 標題 Jaccard 閾值 |
| `DIGEST_SCHEDULE_CRON` | `0 7 * * *` | 何時推 |
| `DIGEST_RUN_ON_START` | false | 容器啟動立刻跑（測試用） |
| `NEWS_DIGEST_TELEGRAM_TOKEN` | （建議用 news bot token） | 不設則 fall back 到 `TELEGRAM_BOT_TOKEN` |
| `TELEGRAM_CHAT_ID` | （你的 chat） | 收件 |
| `USAGE_REPORT_CRON` | `5 7 * * *` | 用量日報何時 |
| `USAGE_REPORT_DAYS` | 7 | 統計區間 |
| `USAGE_REPORT_DETAILED` | true | 分 agent 明細 |

---

## 2. `news_agent`（強 agent）

### 2.1 用例
| 你說 | agent 做 |
|---|---|
| 「過去 7 天推了什麼新聞」 | `list_recent_digests(7)` |
| 「有關 AI 的新聞」 | `search_recent_news("AI")` |
| 「現在科技頭條」 | `fetch_fresh_rss("tech")` — live 抓不等明早 |
| 「現在世界頭條」 | `fetch_fresh_rss("world")` |
| 「重新摘要... (標題+內文)」 | `re_summarize(title, content, style)` |
| 「我這個月用多少 token」 | `get_api_usage(days=30)` |
| 「列出新聞來源」 | `list_sources()` |
| `/start` / `/help` | 顯示用法 |
| `/reset` | 清對話記憶 |

### 2.2 程式結構
```
agents/news_agent/
├── Dockerfile
├── requirements.txt       # httpx, feedparser, python-dotenv
├── main.py                # 長輪詢 + 訊息派發 + /help + setMyCommands
├── agent.py               # ReAct loop + 重複工具偵測
├── tools.py               # 6 個工具的實作
├── tool_specs.py          # OpenAI function-call schema
├── llm_client.py          # NVIDIA Build + tool calls + 用量追蹤
├── prompts.py             # SYSTEM_PROMPT
├── telegram_bot.py        # 長輪詢 + setMyCommands + sendMessage
├── storage.py             # 對話記憶 + Telegram offset
└── usage_tracker.py
```

### 2.3 LLM 工具（6 個）

LLM 看得到並會自選：

| 工具 | 簽名 | 用途 | 動作類型 |
|---|---|---|---|
| `list_recent_digests` | `(days: int = 7)` | 過去 N 天每日 / 每來源推了幾則 | 讀 digest.db |
| `search_recent_news` | `(keyword: str, days: int = 14, limit: int = 20)` | 標題搜尋 | 讀 digest.db |
| `fetch_fresh_rss` | `(category: "tech"\|"world", max_items: int = 6)` | live RSS 抓取 | HTTP |
| `re_summarize` | `(title: str, content: str, style: str = None)` | 對單篇重新摘要 | LLM |
| `list_sources` | `()` | 看 RSS / 排程設定 | env |
| `get_api_usage` | `(days: int = 7)` | LLM API 累計用量 | 讀 /usage/api_usage.db |

**零個寫入工具**。安全。

### 2.4 內部函式索引

| 檔案 | 函式 | 作用 |
|---|---|---|
| `agent.py` | `run(chat_history) -> dict` | ReAct loop |
| | `_call_sig(tool_calls)` | 重複偵測簽名 |
| `tools.py` | `execute(name, args) -> dict` | 工具分派器 |
| | `_digest_conn()` | 唯讀 digest.db |
| `main.py` | `handle_message(message)` | 收 Telegram → 驗 owner → agent.run |
| | `_owner()` | 讀 owner chat_id |
| | `_truncate(text, limit)` | 4096 字元保護 |
| `storage.py` | `save_message / get_recent_history / clear_history` | 對話記憶 |
| | `get_offset / set_offset` | Telegram update_id 持久化 |
| `telegram_bot.py` | `send_message(chat_id, text)` | POST /sendMessage |
| | `send_chat_action(chat_id, "typing")` | 「正在輸入」狀態 |
| | `set_my_commands(commands)` | 啟動時註冊 / 命令選單 |
| | `get_updates(offset, timeout)` | 長輪詢 |

### 2.5 ReAct loop
```
messages = [SYSTEM, ...chat_history]
for i in range(MAX_ITERATIONS=8):
    resp = LLM.chat(messages, tools=TOOL_SPECS)
    if resp.tool_calls:
        if sig == last_sig:  # 偵測重複 → 強制丟工具
            return LLM.chat(messages, tools=None)
        last_sig = sig
        for tc in resp.tool_calls:
            messages.append(execute_tool(tc.name, tc.args))
    else:
        return resp.content
```

### 2.6 Bot 介面增強

啟動時呼叫 `setMyCommands` 註冊 slash command menu：
- `/help` — 顯示用法 + 範例
- `/reset` — 清除對話記憶

Telegram UI 自動顯示「/」按鈕的命令選單。

### 2.7 設定（`.env`）
| 變數 | 預設 |
|---|---|
| `NEWS_AGENT_TELEGRAM_BOT_TOKEN` | （從 @BotFather） |
| `AGENT_OWNER_CHAT_ID` | 你的 chat_id |
| `AGENT_MAX_ITERATIONS` | 8 |
| `AGENT_TOOL_RESULT_MAX_CHARS` | 6000 |
| `NEWS_DIGEST_DB_PATH` | /news_digest_db/digest.db（RO 掛載） |
| `AGENT_NAME` | news_agent |
| `USAGE_DB_PATH` | /usage/api_usage.db |

---

## 3. 共用：Bot 對話視窗、Telegram

兩個 agent 都用 **@<your-news-bot>** 同一個 thread：
- 上午會自動跳「📰 每日摘要」+「📊 用量報告」訊息（news_digest 推的）
- 你打字提問會立刻得到 news_agent 回應

訊息靠 emoji 開頭區分：📰 / 📊 = 自動推；其他 = agent 對話回應。

---

## 4. 已知限制與故障容忍

| 失敗 | 行為 |
|---|---|
| RSS 來源 404 / timeout | 跳過該來源、其他繼續 |
| arXiv 連不上 | 同上 |
| LLM API timeout | 3 次重試（1s/2s 退避） |
| LLM 回非 JSON / 亂格式 | regex 撈 [...] fallback 解析 |
| Llama 重複呼叫同工具 | agent.py 偵測 → 丟工具強制文字回答 |
| Llama 把 int 傳成字串 | tools.py `int(...)` 強制轉型 |
| 容器 OOM | docker `restart: unless-stopped` 自動拉起 |
| 對話歷史過長 | `get_recent_history(max_messages=30)` 限制 |

詳細的 Llama tool-calling 弱點 → 換 Gemini 3 Flash 可改善。

---

## 5. 速查表

**重啟兩個 agent**：
```bash
docker compose -f /root/nemoclaw-practice/agents/docker-compose.yml restart news_digest news_agent
```

**手動觸發新聞推播**：
```bash
docker exec nemoclaw_news_digest python -c "from main import run_digest; run_digest()"
```

**手動觸發日報**：
```bash
docker exec nemoclaw_news_digest python -c "from main import daily_usage_report; daily_usage_report()"
```

**看 news_agent log**：
```bash
docker logs nemoclaw_news_agent -f
```

**清對話**（在 Telegram）：`/reset`

**清整個 DB**：
```bash
docker compose down news_agent
docker volume rm agents_news_agent_data
docker compose up -d news_agent
```
