# 功能對照表（一模一樣的 acceptance criteria）

> 列出舊版 `news_agent` 的**每一個可觀察行為**，Hermes 版必須全部符合。
>
> 來源：`agents/news_agent/{main,agent,tool_specs,tools,llm_client,storage,telegram_bot,prompts,usage_tracker}.py` + `agents/docker-compose.yml`（commit `6974194` 為基準）
>
> Phase 0.2 Hermes 文件研究來源：
> - https://hermes-agent.nousresearch.com/docs/user-guide/configuration
> - https://hermes-agent.nousresearch.com/docs/user-guide/messaging/telegram
> - https://hermes-agent.nousresearch.com/docs/user-guide/features/tools
> - https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp
>
> 欄位說明：
> - **舊版實際行為** = 從 code 抄出來（已對照 commit 6974194）
> - **Hermes 對應** = Phase 0.2 從官方文件查到的、或標 ❓ 待 Phase 0.3 實測
> - **驗證方式** = Phase 4 / 5 怎麼證明新版做到了
> - **狀態** = ⬜ 未驗、✅ 通過、❌ 不通過、🚧 阻塞（見下方「阻塞風險」章節）

---

## ⚠️ 阻塞風險（必須在 Phase 2 之前解決）

Phase 0.2 研究發現的**會打破「一模一樣」承諾**的關鍵問題：

| # | 風險 | 影響 | 待解方案候選 |
|---|---|---|---|
| **R1** | Hermes 的 70+ 內建 tools **無法關閉**（文件未列關閉方式），LLM 會同時看到 `web_search`、`terminal`、`browser`、`file ops` 等 | LLM 可能改用 `web_search` 取代 `fetch_fresh_rss`、用 `terminal` 取代 `list_recent_digests`。**E 章節全部受影響** | (a) 用 system prompt 強硬指定「只能用 news_*」（不可靠）<br>(b) 看 source code 找關閉 built-in 的隱藏設定<br>(c) 接受非 100% parity，但 Phase 5 補測「LLM 是否真的會用我們的 tool」 |
| **R2** | Hermes 沒有公開 **LLM call usage callback / middleware**（文件未列） | F1/F2 跨 agent 用量追蹤會斷，07:05 用量日報少掉 news_agent 那行 | (a) 寫一個本地 OpenAI-compatible proxy，base_url 指向它，proxy 轉發到 NVIDIA Build 並寫 usage DB<br>(b) 解析 `~/.hermes/logs/` 事後撈 |
| **R3** | Hermes 內建 `/help` 是框架自己的說明，**會蓋掉我們的 HELP_TEXT**；setMyCommands 也不會自動註冊我們的指令 | B2 不通過 | (a) 把 HELP_TEXT 改成由我們的 MCP tool `show_help` 提供，建議使用者問「help」而非用 slash<br>(b) BotFather 手動 setcommands 寫上「help — News Agent 用法」但會與 Hermes 內建衝突 |
| **R4** | Hermes 用 **MCP server** 當外部 tool 機制，沒有 native Python plugin。我們 6 個 tool 要全部包成一個 MCP server（額外 process） | Phase 2 工作量增加；資源佔用增加（Hermes 容器 + MCP server 容器或 subprocess） | 已知，列入 task-checklist Phase 2 |
| **R5** | Hermes 記憶用 **FTS5 + LLM 摘要**，跟我們「最近 30 則訊息直接餵 LLM」**機制不同**。D2「30 訊息上限」概念對不上 | 對話品質 / token 用量都會跟舊版有別 | 接受差異，但要在 Phase 5 比對「同樣問句」舊新版回應是否一致 |
| **R6** | Hermes 預設**會自動建 skill**（寫到 `~/.hermes/skills/`），長期會自我改變行為 | 違反「一模一樣」（行為會隨時間飄移） | (a) `skills: {guard_agent_created: true}` 要求每次審核 → 等於關掉<br>(b) 看有沒有完全 disable 的設定（文件未列） |
| **R7** | Hermes `/reset` 是內建，但機制是 Hermes 的 session，不一定能精準對應我們 SQLite `conversation` table 的 chat_id clear | B3 行為可能略不同 | Phase 5 實測 `/reset` 後 LLM 是否真的忘掉前面對話 |
| **R8** | Hermes ACL 用 **`TELEGRAM_ALLOWED_USERS`（Telegram user ID）**，舊版我們存的是 **chat_id**（私訊時兩者相同，群組時不同） | B1 設定值要換 | 用 BotFather `/getme` 對應或實測拿到 user ID |

**建議決策**：R1 + R2 是「**真•阻塞**」，不解決就無法 100% parity。如果無法解決，要決定：
- 降規為「**~80% parity**」，明確列哪些行為會不同
- 或暫停 migration，等 Hermes 加上對應功能

---

## A. Telegram 整合

| # | 舊版實際行為 (commit 6974194) | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| A1 | `telegram_bot.get_updates(offset+1, timeout=25)` 長輪詢，**不對外開 port**（`main.py:120`） | ✅ Hermes Telegram 預設 long-polling，outbound only。env `TELEGRAM_WEBHOOK_URL` 可選 webhook（**不啟用**） | `ss -tlnp` host 上 news_agent 容器不應 listen 任何 port | ⬜ |
| A2 | Bot：`@<your-news-bot>`；token 從 env `NEWS_AGENT_TELEGRAM_BOT_TOKEN` | ✅ Hermes 用 `TELEGRAM_BOT_TOKEN` env（在 `~/.hermes/.env`）— 把舊 token 填進去即可 | 對 bot 講話有回應 | ⬜ |
| A3 | 啟動時 `setMyCommands` 註冊 `/help` `/reset` 到 Telegram UI（`main.py:111`、`telegram_bot.py:39`） | 🚧 **R3 阻塞**：Hermes 不自動 setMyCommands。需 BotFather 手動 `/setcommands` 寫進去，且會與 Hermes 內建 `/help` 衝突 | Telegram UI `/` 跳出 `/help` `/reset` 兩項 | 🚧 |
| A4 | `send_chat_action(chat_id, "typing")` 在處理前送（`main.py:69`） | ✅ Hermes Telegram 內建 typing 指示 | 對話時看到「對方正在輸入...」 | ⬜ |
| A5 | 回應若 > 3500 字 → 截斷加 `\n…(truncated)`（`main.py:46`）；底層 `send_message` 若仍 > 3800 字會切多訊息（`telegram_bot.py:8, 63`） | ❓ Hermes 應該有自己的長訊息處理（streaming + chunking 文件提過），但**閾值是多少未知** | 故意觸發超長 tool result，看回應結尾或被切幾段 | ⬜ |
| A6 | polling 拋例外時 `time.sleep(5)` backoff 重試（`main.py:131-132`） | ❓ Hermes 內部處理 polling 失敗的策略未文件化 | 拔網路 5 秒後恢復，bot 應自動繼續 | ⬜ |
| A7 | `update_id` offset 寫進 SQLite `tg_offset` 表，重啟不重複處理（`storage.py:35-47`） | ✅ Hermes 自帶 `~/.hermes/state.db` 存 session 與 offset | 重啟容器後再講話，舊訊息不被再跑一次 | ⬜ |

## B. 權限 / 對話控制

| # | 舊版實際行為 | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| B1 | Owner-only：`AGENT_OWNER_CHAT_ID`（fallback `TELEGRAM_CHAT_ID`），非該 chat_id 的訊息 log 後丟（`main.py:42-55`） | ✅ Hermes `TELEGRAM_ALLOWED_USERS` (comma-separated **user IDs**, **不是 chat_id**)。**R8**：私訊情境下 user_id == chat_id，所以可以直接拿舊值來填 | 用另一個 Telegram 帳號講話、應**無回應**，log 應有警告 | ⬜ |
| B2 | `/start` 與 `/help` 都回固定 `HELP_TEXT`（含 **7 個範例**：過去 7 天新聞 / AI 新聞 / 科技頭條 / 世界頭條 / 列新聞來源 / token 用量 / 重新摘要；+ 兩個 slash command 說明；+ 新聞來源說明）（`main.py:18-33`） | 🚧 **R3 阻塞**：Hermes 內建 `/help` 顯示框架自己的說明。可能要把 HELP_TEXT 改成 MCP tool 或 skill | 對 bot 講 `/help`，**逐字比對**舊版文字 | 🚧 |
| B3 | `/reset` 清該 chat_id 的對話歷史，回「🗑 對話清空。」（`main.py:64-67`） | ⚠️ Hermes 有內建 `/reset`（重置 session）；訊息文字會不同；機制是 Hermes 自家 session，**不是直接 DELETE 我們的 conversation table** | `/reset` 後問「我剛說什麼」應答不知道 | ⬜ |
| B4 | 空訊息（純空白）不回應（`main.py:58`） | ❓ Hermes 行為未文件化 | 送純空白 → bot 不應回 | ⬜ |

## C. Agent loop 行為

| # | 舊版實際行為 | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| C1 | 最大迭代 8（`agent.py:12`，env `AGENT_MAX_ITERATIONS`） | ✅ Hermes config: `agent: {max_turns: 8}`（預設 90） | 觸發長 tool chain，回應應在 8 步內結束 | ⬜ |
| C2 | 連續兩輪 tool call 簽章相同 → 強制 `tools=None` 最終答覆 + 回 `(LLM 重複呼叫工具但拿不出結論...)`（`agent.py:44-54`） | ❓ Hermes 是否有等效機制？文件未提。可能要靠 max_turns 自然中止 | 故意問會鬼打牆的問題，回應應在合理步數內結束、不無限 loop | ⬜ |
| C3 | tool result > 6000 字截斷加 `..."truncated":true}`（`agent.py:13, 67-68`） | ✅ Hermes config: `tool_output: {max_bytes: 6000}`（預設 50000） | 觸發大量 RSS fetch，看 tool result 是否截斷 | ⬜ |
| C4 | 多步回應結尾追加 `_(N steps, M tool calls)_`（iterations > 1 才加）（`main.py:91-92`） | 🚧 自家格式化，Hermes 不會自動加。需 workaround（post-processing 或捨棄此項） | 多步問題，回應結尾應有此字串 | 🚧 |
| C5 | model: `meta/llama-3.3-70b-instruct`；base URL: `https://integrate.api.nvidia.com/v1` | ✅ 在 `~/.hermes/config.yaml` 設 `base_url` + `model`；env `OPENAI_API_KEY` 填 NVIDIA Build key | `hermes config show` 與啟動 log | ⬜ |
| C6 | 主對話 `temperature=0.2, max_tokens=1200`；fallback `temperature=0.3, max_tokens=600`（`agent.py:33, 48`） | ❓ Hermes 是否暴露 temperature / max_tokens 設定未明 | 查 Hermes config / 啟動 log | ⬜ |
| C7 | Agent crash 時回 `⚠️ Agent 失敗：{ExceptionType}: {msg}`（`main.py:75-77`） | 🚧 自家格式化，Hermes 不會這樣寫。差異接受或加 wrapper | 觸發 crash（拔 LLM API key），看回應 | 🚧 |

## D. 對話記憶

| # | 舊版實際行為 | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| D1 | 每 chat_id 一條對話歷史，SQLite `conversation` 表，跨重啟保留（`storage.py:21-34`） | ✅ Hermes `~/.hermes/state.db` 自動 per-chat session（key `agent:main:telegram:dm:{chat_id}:{thread_id}`） | 講話 → `docker restart` → 問「我剛說什麼」應記得 | ⬜ |
| D2 | 每次餵 LLM 最近 30 則（`main.py:73`） | 🚧 **R5**：Hermes 用 FTS5 + LLM 摘要，**機制不同**。可能透過 `compression` 設定間接控制 | 對話 35 輪後第 36 輪，比對 Hermes 給 LLM 的 context 包含多少歷史 | 🚧 |
| D3 | 存 role: user / assistant(+tool_calls) / tool(+tool_call_id)（`storage.py:50-58`） | ✅ Hermes 必然存 tool messages 才能跨 session 重建 | 查 `~/.hermes/state.db` schema | ⬜ |

## E. 6 個 Tools 的精準行為 — 🚧 R1 阻塞

> Tool 簽章與行為來源：`agents/news_agent/tool_specs.py` + `tools.py`
>
> **🚧 全部 R1 阻塞**：Hermes 70+ 內建 tools 無法關閉，LLM 可能改用 `web_search` 取代 `fetch_fresh_rss` 等。實作方式：寫一個 **MCP server** 把以下 6 個 tool 包起來（R4），但無法保證 LLM 會優先選我們的。

| Tool | 參數 / 預期 | MCP 實作來源 | 狀態 |
|---|---|---|---|
| **E1 list_recent_digests** | `days: int = 7` → `{days, total_items, by_day_source[]}`。讀 `news_digest` 共掛 `digest.db` (`/news_digest_db/digest.db` ro)（`tools.py:38-57`） | MCP server 讀 mounted SQLite | 🚧 |
| **E2 search_recent_news** | `keyword: str (req), days: int = 14, limit: int = 20` → `{keyword, days, count, matches[{title, source, url, sent_at}]}`（`tools.py:62-78`） | MCP server 讀同一 DB | 🚧 |
| **E3 fetch_fresh_rss** | `category: "tech"\|"world" (req), max_items: int = 6` → `{category, feeds, count, items[{source, title, url, summary}]}`。來源 env `TECH_RSS_FEEDS` / `WORLD_RSS_FEEDS`（`tools.py:83-103`） | MCP server 用 feedparser | 🚧 |
| **E4 re_summarize** | `title: str (req), content: str (req), style: str (opt)` → `{title, summary, style}`。LLM 摘要：sys「你是繁中新聞摘要員」、user 內含 title + content[:2000] + style（`tools.py:108-125`） | MCP server 自己呼 LLM（要寫進 usage tracker — R2 阻塞） | 🚧 |
| **E5 list_sources** | 無參數 → `{tech_rss, world_rss, schedule, include_arxiv}`（`tools.py:130-136`） | MCP server 讀 env | 🚧 |
| **E6 get_api_usage** | `days: int = 7` → `{days, overall, by_agent[]}`。讀 shared `/usage/api_usage.db`（`tools.py:141-142` → `usage_tracker.stats`） | MCP server 讀 shared DB | 🚧 |

**對 LLM 的工具優先順序**：舊版有 `prompts.py` SYSTEM_PROMPT 明確指示「過去推了什麼 → list_recent_digests / search_recent_news」、「現在頭條 → fetch_fresh_rss」等。新版必須在 Hermes system prompt 加同樣指示**並強調「不要使用 web_search / browser / terminal」**，以對抗 R1。

## F. 跨 agent 整合

| # | 舊版實際行為 | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| F1 | 每次 LLM 呼叫的 `usage_tracker.log_call(...)` 寫入共用 `/usage/api_usage.db`（`llm_client.py:50-55`） | 🚧 **R2 阻塞**：Hermes 沒文件化的 LLM callback。可能解：寫本地 proxy 攔截 | 對話一次 → 查 usage DB 新筆 | 🚧 |
| F2 | 隔天 07:05 用量日報（在 `news_digest` 容器跑）能列到 news_agent 行 | 取決於 F1 | 等一天看日報 | 🚧 |
| F3 | `list_recent_digests` / `search_recent_news` 讀的是 `news_digest` 的 `digest.db`（ro mount） | ✅ MCP server 容器仍掛同一 volume | 對 bot 問「過去 7 天推了什麼」應有實際內容 | ⬜ |

## G. 部署 / 運維

| # | 舊版實際行為 | Hermes 對應 | 驗證方式 | 狀態 |
|---|---|---|---|---|
| G1 | 容器名 `nemoclaw_news_agent`（`docker-compose.yml:61`） | ✅ container_name 沿用 | `docker ps` | ⬜ |
| G2 | `restart: unless-stopped`（`docker-compose.yml:63`） | ✅ docker-compose 同設 | `docker inspect` | ⬜ |
| G3 | `mem_limit: 200m`（`docker-compose.yml:64`）；舊版實際 ~80 MB | ⚠️ Hermes runtime + MCP server **預估 200–300 MB**，可能要把 mem_limit 調高到 300m 並砍別處 | `docker stats --no-stream` 連續 24h | ⬜ |
| G4 | `signal.signal(SIGTERM/SIGINT, ...)` graceful stop（`main.py:114-115`） | ❓ Hermes signal handling 未文件化 | `docker stop` 應在 10 秒內乾淨退出 | ⬜ |

## H. 額外整合（compose 設定）

| # | 舊版實際行為 | Hermes 對應 | 狀態 |
|---|---|---|---|
| H1 | volumes：`news_agent_data:/data`, `api_usage_data:/usage`, `news_digest_data:/news_digest_db:ro` | 新版：Hermes 容器需掛 `~/.hermes` persistence + MCP server 需掛 `/usage` + `/news_digest_db` | ⬜ |
| H2 | env：`DB_PATH`, `AGENT_NAME=news_agent`, `USAGE_DB_PATH`, `NEWS_DIGEST_DB_PATH`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT`, `TECH_RSS_FEEDS`, `WORLD_RSS_FEEDS`, `NEWS_AGENT_TELEGRAM_BOT_TOKEN`, `AGENT_OWNER_CHAT_ID`, `DIGEST_SCHEDULE_CRON`, `DIGEST_INCLUDE_ARXIV` | 新版要對應到 Hermes 的 `~/.hermes/.env` + `~/.hermes/config.yaml` + MCP server 自己的 env | ⬜ |

---

## Acceptance gate

**A / B / C / D / E / F / G / H 全部 ✅，本 migration 才算完成。**

**目前 Phase 0 結論**：8 項 🚧 阻塞（R1–R8），其中 **R1 + R2 是真•阻塞**。不解決就無法 100% parity。Phase 0.3（本機試裝 Hermes）的首要任務是驗證或解掉 R1 / R2 / R6。
