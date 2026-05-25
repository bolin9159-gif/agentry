# 現況：hermes_news 完整結構 + vs. 舊 news_agent

> **建立日期**：2026-05-21
> **基準 commit**：`8ed3e79`（最後一次 deploy 後的 fix）
> **狀態**：已上線、Telegram 對話功能可用、`/new` 後 SOUL.md persona 生效。**部分功能仍與舊版有差**（見 §7、§8）。

---

## 1. 線上實際狀態（剛 snapshot）

| 項目 | 值 |
|---|---|
| 容器名 | `hermes_news`（舊版是 `nemoclaw_news_agent`） |
| Image | `agents-hermes_news:latest` |
| Image 大小 | **2.81 GB**（舊版 124 MB，**23 倍**） |
| RAM 用量 | 239.7 MiB / 300 MiB（**80%**，逼近上限） |
| PIDs | 11（gateway main + MCP subprocess + Hermes 內部 thread/process） |
| Bot | `@<your-news-bot>`（沿用同 token） |
| Telegram 連線 | long-polling，無 inbound port |
| LLM provider | `nvidia`（Hermes 原生）→ NVIDIA Build API |
| Model | `meta/llama-3.3-70b-instruct` |
| MCP tools | 6 個 `mcp_news_agent_*` 全部註冊 |
| Volume（新） | `agents_hermes_news_data` → `/root/.hermes` |
| Volume（保留） | `agents_news_agent_data`（舊對話歷史；觀察期過了才刪） |

主機 RAM 整體：961 MB total / **307 MB available**（裝完 hermes_news 後變緊）。

---

## 2. 組件圖

```
┌────────────────────────────────────────────────────────────────┐
│  container: hermes_news (mem_limit 300m, restart unless-stopped)│
│                                                                │
│  PID 1: /usr/local/bin/hermes gateway run                      │
│    └── Telegram long-polling (outbound only)                   │
│    └── Reads /root/.hermes/SOUL.md (persona) on every message  │
│    └── Reads /root/.hermes/config.yaml (model, mcp_servers...) │
│    └── Reads /root/.hermes/.env (NVIDIA_API_KEY, TELEGRAM_*)   │
│    └── Writes /root/.hermes/state.db (sessions + messages_fts) │
│    └── Writes /root/.hermes/logs/{gateway,agent,errors}.log    │
│                                                                │
│  PID 11 (lazy-spawned on first tool call):                     │
│    /usr/local/bin/python /app/mcp_server.py                    │
│    └── stdio MCP protocol with Hermes                          │
│    └── 6 tools: list_recent_digests, search_recent_news,       │
│                 fetch_fresh_rss, re_summarize,                 │
│                 list_sources, get_api_usage                    │
│    └── Env scrubbed by Hermes — only what's declared in        │
│        config.yaml mcp_servers.news_agent.env passes through   │
│                                                                │
│  Volume mounts:                                                │
│    hermes_news_data:/root/.hermes     (persists state, persona)│
│    api_usage_data:/usage              (cross-agent usage DB)   │
│    news_digest_data:/news_digest_db:ro (digest.db, read-only)  │
└──────────┬─────────────────────────────────────┬───────────────┘
           │                                     │
   ┌───────▼──────────┐                  ┌───────▼─────────────┐
   │ Telegram         │                  │ NVIDIA Build API    │
   │ api.telegram.org │                  │ integrate.api.nvidia│
   │ @<your-news-bot>_  │                  │ /v1/chat/completions│
   │ bot              │                  │ (Hermes main loop)  │
   └──────────────────┘                  │                     │
                                          │ (mcp_server.py for │
                                          │  re_summarize too) │
                                          └─────────────────────┘
```

---

## 3. 程式碼結構：`agents/hermes_news/`

| 檔案 | 行數 | 用途 |
|---|---|---|
| `Dockerfile` | 33 | python:3.12-slim → install Hermes via curl/install.sh → snapshot `/root/.hermes` 到 `/opt/hermes-defaults` → 安裝 MCP server deps → copy mcp_server.py + entrypoint |
| `requirements.txt` | 4 | `mcp==1.2.0, httpx, feedparser, python-dotenv`（MCP server 用） |
| `entrypoint.sh` | ~55 | (1) 首次開機 hydrate `/root/.hermes` 從 defaults snapshot；(2) envsubst 寫 `config.yaml`；(3) 寫 `.env`（含 NVIDIA_API_KEY）；(4) **覆寫 `SOUL.md` persona**；(5) `exec hermes gateway run` |
| `config/config.yaml.tpl` | ~75 | Hermes 設定模板：`model.provider=nvidia` + `agent.max_turns=8` + `tool_output.max_bytes=6000` + `skills.guard_agent_created=true` + `display.personality=news_agent` + `mcp_servers.news_agent` 完整 env 透傳 |
| `mcp_server.py` | ~270 | 6 個 tool 從 `agents/news_agent/tools.py` 逐字移植，內嵌精簡版 `usage_tracker` 與 `llm_client`（`re_summarize` 用） |
| `README.md` | ~30 | 短指引、指回 docs/ |

舊 `agents/news_agent/` 保留中，**未刪**（rollback 用，觀察期過後再刪）。

---

## 4. Hermes runtime 在 `/root/.hermes/` 內的關鍵檔案

| 檔案 | 來源 | 我們的關係 |
|---|---|---|
| `SOUL.md` | entrypoint 每次開機**覆寫** | **persona 真正的來源**。Hermes 每則訊息重讀。我們寫入 36 行繁中 prompt（從舊 `prompts.py` 移植） |
| `config.yaml` | entrypoint envsubst 從 `config.yaml.tpl` | 91 行；定義 provider、tool 限制、MCP server 啟動方式 |
| `.env` | entrypoint heredoc 每次開機重寫 | `TELEGRAM_BOT_TOKEN` / `TELEGRAM_ALLOWED_USERS` / `NVIDIA_API_KEY` 3 個值 |
| `state.db` | Hermes 自己維護 | 對話 session、messages_fts 全文搜尋索引、跨 session 記憶（FTS5） |
| `skills/` | Hermes 內建 + 自動建立 | 我們設了 `guard_agent_created: true`，新 skill 要審核才會寫入 |
| `logs/{gateway,agent,errors}.log` | Hermes 寫 | debug 用 |
| `node/` | install.sh 裝的 | Hermes 內建 browser tools 用（我們不會用，吃 image 大小） |

---

## 5. 部署過程：7 個 commit、7 個 fix

依時序：

| Commit | 修了什麼 |
|---|---|
| `b97f1c1` | Phase 1 prep — 全新 hermes_news 目錄、runbook、validators（最初猜的版本） |
| `f6ab9ac` | Build 失敗：installer 要 `xz-utils` 解 Node tarball；加裝。同時用 `/opt/hermes-defaults` snapshot + entrypoint hydrate 防 volume mount 蓋掉 installer 寫入的檔案 |
| `c5c6f70` | `hermes gateway start` 在 Docker 裡會抱怨「不適用」，binary 自己提示要用 `gateway run` |
| `40c98ad` | `RuntimeError: No LLM provider configured` — `OPENAI_API_KEY` 不被識別；改 `NVIDIA_API_KEY`，config 結構從 top-level 改成 `model.{provider,default}` 巢狀 |
| `2cbda26` | Telegram 用 kawaii 預設 personality、不知道 RSS tool 怎麼用；把舊 `prompts.py` 內容寫進 `agent.personalities.news_agent` + `display.personality: news_agent` |
| `2fea794` | MCP subprocess 拿不到 env vars — Hermes scrubs env，只剩 PATH。在 `mcp_servers.news_agent.env` 明示傳每一個 |
| `a89a790` | MCP 註冊失敗 `pydantic validation: input_value=False/60`；YAML 把 `false` / `60` 解成 bool/int 但 schema 要 string；env 值全部加引號 |
| `8ed3e79` | LLM 還是看不到 news_agent prompt — Hermes 從 `~/.hermes/SOUL.md` 載 persona、不是從 config；`personalities:` 只服務 `/personality` 指令。改 entrypoint 直接寫 SOUL.md |

每個 fix 都是 deploy 跑出 error log → 對症 → 改 → 重 build。沒有一個是看 docs 就猜對的。

---

## 6. 舊 news_agent vs hermes_news 對照

### 6.1 架構層

| 維度 | 舊 news_agent | 新 hermes_news |
|---|---|---|
| Agent runtime | 自寫 ReAct loop（`agent.py` ~75 行） | Hermes gateway（黑箱、~140K LOC） |
| Tool 註冊機制 | OpenAI function-call schema 直接傳 LLM | MCP server stdio subprocess |
| LLM provider | 自寫 `llm_client.py` 直接 POST NVIDIA Build | Hermes 的 `nvidia` provider |
| Persona / prompt | `prompts.py` 一個常數，每次帶入 messages | `~/.hermes/SOUL.md`，Hermes 每訊息重讀 |
| 對話記憶 | SQLite `conversation` 表，最近 30 則訊息直接餵 LLM | Hermes `state.db` + FTS5 全文搜尋 + 自動壓縮 |
| Telegram 對接 | 自寫 `telegram_bot.py` 100 行 long-polling | Hermes 內建 Telegram gateway |
| 啟動指令 | `python main.py` | `hermes gateway run` |
| 重複 tool call 偵測 | 自寫 `_call_sig()` + 強制 `tools=None` fallback | 靠 `agent.max_turns=8` 自然中止；無等效 fallback |
| Slash commands | 自寫 `/help` `/reset`，setMyCommands | Hermes 內建一堆（`/help` `/new` `/reset` `/personality` `/sethome` `/model` ...） |
| Image 大小 | 124 MB | **2.81 GB** |
| RAM 用量（實測） | ~80 MB | **240 MB**（80% of mem_limit） |
| 容器啟動時間 | < 2 秒 | ~10 秒 |

### 6.2 對使用者可見行為

| 行為 | 舊 news_agent | hermes_news（現況） |
|---|---|---|
| Bot 帳號 | `@<your-news-bot>` | 同（沿用 token） |
| Owner-only | `AGENT_OWNER_CHAT_ID` 比對 chat_id | `TELEGRAM_ALLOWED_USERS` 比對 user_id（DM 兩者同） |
| `/help` 內容 | 自訂 HELP_TEXT，7 個範例 + 兩個 slash command + 來源 | **Hermes 內建說明**，列 30 多個內建指令；我們的 7 範例**消失** |
| 對話語言 | 強制繁中（system prompt） | 強制繁中（SOUL.md，第一次 `/new` 後生效） |
| 列新聞每則附 URL | 強制規則，從 tool 結果撈 url | 同規則寫進 SOUL.md；LLM 大致遵守、偶爾漏 |
| 多步回應結尾 `_(N steps, M tool calls)_` | 有 | 無（Hermes 不提供此 metadata） |
| Tool 結果截斷 | 6000 字加 `..."truncated":true}` | 6000 字（`tool_output.max_bytes`），格式由 Hermes 決定 |
| Agent crash 回覆 | `⚠️ Agent 失敗：{Exception}` | Hermes 自家錯誤訊息（英文） |
| 對話 session 切換 | `/reset` 清 SQLite | `/new` 開新 session（舊 session 不刪）、`/reset` 也是 Hermes 內建 |

### 6.3 跨 agent 整合

| 整合點 | 舊 news_agent | hermes_news |
|---|---|---|
| 寫共用 `api_usage.db` | ✅ 每次 LLM 呼叫透過 `usage_tracker.log_call` | ⚠️ **只有 mcp_server.py 的 `re_summarize` 會寫**；Hermes 自己的 LLM 主對話呼叫不會（R2 未解） |
| 07:05 用量日報統計 | `news_agent` 行有完整數字 | `hermes_news` 行**只算 re_summarize 的部分**；主對話 token 不在內 |
| 讀 `news_digest` 的 `digest.db` | ✅ MCP server `list_recent_digests` / `search_recent_news` |
| `nemoclaw_news_digest` 每日 07:00 推播 | 完全沒動，沿用舊格式 |

---

## 7. 已驗證的功能

- ✅ Container 啟動穩定（已跑 30+ 分鐘無 restart）
- ✅ Telegram bot 連線、訊息收發
- ✅ Owner-only ACL（`TELEGRAM_ALLOWED_USERS`）
- ✅ NVIDIA Build LLM 呼叫成功
- ✅ MCP server 6 tool 全註冊 (`mcp_news_agent_*`)
- ✅ `fetch_fresh_rss(category=tech)` 實際從 HN/The Verge 抓到 6 條（screenshot 證實）
- ✅ R1（LLM 優先選 MCP tool 而非 web_search / browser）— **預期會失敗、實際通過**
- ✅ `agent.max_turns=8` 生效（log 確認 `budget=N/8`）
- ✅ Skills `guard_agent_created=true` 生效（觀察期繼續看 skills/ 是否真的不被寫入）
- ✅ `display.personality + SOUL.md` 機制（**僅在 `/new` 後新 session 才會吃到新 SOUL.md**）

---

## 8. 已知未解 / 行為與舊版有差

對應 [feature-parity.md](./feature-parity.md) 的 R1–R8 阻塞風險，更新狀態：

| 風險 | Phase 0 預估 | 部署後實況 |
|---|---|---|
| **R1** 70+ 內建 tool 不可關 | 🔴 高 | ✅ 實測 LLM 會選我們的 MCP tool；prompt 強化「不要用 web_search」有用 |
| **R2** LLM usage callback 缺失 | 🔴 高 | ⚙️ workaround 已上：`hermes_usage_sync.py` sidecar 輪詢 `state.db` 把 token delta 寫進 `api_usage.db`（見 §8.1） |
| **R3** /help 被內建蓋掉 | 🟡 中 | ⚙️ workaround 已上：SOUL.md 加 keyword 規則（說明 / 怎麼用 / 範例 / help → 列舊版 HELP_TEXT）；BotFather setdescription 仍待手動做 |
| **R4** 工具要包 MCP server | 🟡 中 | ✅ 已實作，正常運作 |
| **R5** 記憶機制不同 | 🟡 中 | ⚠️ Hermes 用 FTS5 + LLM 摘要，**容器重啟前後行為待觀察** |
| **R6** 自動建 skill 行為飄移 | 🟢 低 | ⚠️ `guard_agent_created: true` 已設、未長期驗證 |
| **R7** /reset 對應 Hermes session | 🟢 低 | ✅ Hermes 用 `/new` 開新 session，OK |
| **R8** ACL 用 user ID 不是 chat_id | 🟢 低 | ✅ DM 兩者同值，未踩到問題 |

**其他額外發現的差異**：

- Hermes Telegram menu 限制 30 個指令，Hermes 內建吃光配額，我們無法加自訂指令到 UI（要 `/commands` 看完整列表）
- Hermes 主對話為了「skill loading」會做額外 LLM 呼叫，token 用量比舊版高（量化待觀察 — R2 sidecar 上線後就能看到真實數字）
- Container 啟動會自動下載 Node.js + uv + Python 3.11（為了 browser tools — 我們用不到但無法跳過）
- **Llama-3.3-70B 對「換行格式」不嚴格**：SOUL.md 寫的「每則三行」實測會被壓成一行；改成 markdown bullet 後仍如此。換不換 Hermes 都會撞這個（模型限制、非框架限制），先接受

### 8.1 R2 workaround — usage_sync sidecar

| 項目 | 值 |
|---|---|
| 檔案 | `agents/hermes_news/hermes_usage_sync.py`（~120 行） |
| 啟動方式 | `entrypoint.sh` 用 `nohup ... &` 背景跑，與 `hermes gateway run` 並存 |
| 輪詢週期 | 預設 5 分鐘（env `USAGE_SYNC_INTERVAL_SEC` 可改） |
| 資料來源 | `/root/.hermes/state.db` 的 `sessions` 表（input_tokens / output_tokens / api_call_count / model） |
| 資料目標 | `/usage/api_usage.db` 的 `api_calls` 表（與舊 `usage_tracker.log_call()` 寫的同一張） |
| 去重機制 | `api_usage.db` 新增 `hermes_session_sync` 表，per-session 記 high-water mark |
| 失敗模式 | sidecar 死掉 → 容器繼續跑、usage 同步延遲；不影響使用者體驗 |
| log | `/root/.hermes/logs/usage_sync.log` |

行為：每次輪詢算每個 session 的 token / api_call_count delta，把 token 量按 call 數**等比例切分**塞 `delta_calls` 筆 row 進 `api_calls`。這樣 07:05 日報的 `COUNT(*)` 與 `SUM(total_tokens)` 都會跟舊版可比。

驗證方式：對 bot 講幾句話 → 等 5 分鐘 → `docker exec hermes_news python -c "import sqlite3; c=sqlite3.connect('/usage/api_usage.db'); print(c.execute(\"SELECT COUNT(*), SUM(total_tokens) FROM api_calls WHERE agent='hermes_news'\").fetchone())"`

### 8.2 R3 workaround — HELP_TEXT 走 LLM

兩件事組合：

1. **SOUL.md 加 keyword 規則**：若使用者輸入「說明 / 怎麼用 / 範例 / 用法 / help / 你能做什麼」，LLM 回固定 HELP_TEXT（含舊版 7 範例 + slash 指令 + 新聞來源）
2. **BotFather setdescription**（手動、一次性）：在 `@BotFather` 對 `@<your-news-bot>` 講 `/setdescription`，把 「📰 News Agent — 用自然語言查新聞、用量、重新摘要」 之類短句設進去，讓首次開 chat 的 profile page 顯示

跟舊版差異：
- 舊版 `/help` 是純 string 比對、即時、token 0 — 新版每次要走一輪 LLM
- 但 user 體感「我問怎麼用、會得到範例」是成立的

---

## 9. 在哪裡改什麼

| 想改什麼 | 改哪 | 重新 deploy？ |
|---|---|---|
| persona / 語氣 / 工具優先順序 | `agents/hermes_news/entrypoint.sh` 內的 SOUL.md heredoc | 改 entrypoint → rebuild → `up -d --force-recreate` → user `/new` |
| Tool 行為 / 加新 tool | `agents/hermes_news/mcp_server.py` | rebuild + up |
| 模型 / temperature / max_turns | `agents/hermes_news/config/config.yaml.tpl` | rebuild + up |
| Telegram bot token / owner | `agents/.env`（gitignored） | 只需 `up -d --force-recreate`，不用 rebuild |
| RAM 上限 | `agents/docker-compose.yml` 的 `mem_limit` | `up -d --force-recreate` |
| 加新 MCP server | `agents/hermes_news/config/config.yaml.tpl` 的 `mcp_servers:` 加區塊 | rebuild + up |

---

## 10. 還沒做、刻意延後的事

- **Phase 4 完整 feature-parity 驗收**：[feature-parity.md](./feature-parity.md) 的 A–G 全表 7 個 ⬜ 還沒打勾
- **Phase 5 測試計畫**：[test-plan.md](./test-plan.md) 30+ 案例還沒跑
- **Phase 6 觀察期 7 天**：剛 deploy，要等
- **BotFather setdescription**：R3 workaround 的手動部分，3 分鐘的事
- **刪除舊 `agents/news_agent/` 目錄 + `news_agent_data` volume**：觀察期過了再做（rollback 路徑要靠它）
- **更新 [agent-news.md](../agent-news.md)**：news_agent 段落還是舊版的內容
- **更新 [architecture-overview.md](../architecture-overview.md)**：第 6 節「強 agent 多了什麼」描述還是舊 ReAct loop / 重複工具偵測
- **量化 token 用量差距**：R2 sidecar 上線後等 1–2 天，比較 hermes_news vs 舊 news_agent 同類問題的 token 消耗

---

## 12. 轉成 Hermes 的優缺點（給 future-self / 評估其他 agent 是否也要 migrate）

### ✅ 優點

| # | 項目 | 強度 |
|---|---|---|
| 1 | **R1 出乎預期通過** — LLM 真的選 MCP tool 而不是 web_search/browser | 大 |
| 2 | **跨平台 messaging 一行設定** — 之後想加 Discord/Slack/WhatsApp/Signal 只要 `~/.hermes/.env` 加 token、不寫 code | 大（若未來用得到） |
| 3 | **內建 secret redaction** — log/response 自動洗掉 secrets | 中 |
| 4 | **FTS5 跨 session 記憶** — 「上週聊過 X」可查 | 中 |
| 5 | **Skills 系統**（agent 自學 workflow 的潛力） | 小（沒驗證、可能噪音 > 訊號） |
| 6 | **持續開發中** — 升版會帶來新功能 | 雙面（也代表會壞） |
| 7 | **MCP 是業界標準** — 學 Hermes ≈ 學 Claude Desktop / 其他 MCP 客戶端 | 中 |
| 8 | **省 ~250 行 ReAct loop 自寫程式** | 小（自寫並不複雜） |

### ❌ 缺點

| # | 項目 | 嚴重度 |
|---|---|---|
| 1 | **Image 2.81 GB**（vs 124 MB）；**RAM 240/300 MB（80%）** — 1 GB Linode 主機 available RAM 從 ~400 MB 掉到 ~310 MB | 大 |
| 2 | **R2** — 主對話 token 不入帳；workaround 已做但有 5 min 延遲、是 session-level aggregate（非每次 call 精確） | 中（已緩解） |
| 3 | **R3** — /help 被內建蓋；workaround 走 LLM 而非 string lookup | 小（已緩解） |
| 4 | **黑箱 agent loop** — 自寫的「重複 tool call 偵測 / 強制 tools=None fallback / Llama 參數型別強轉」這類 hot-fix **沒地方塞** | 大（撞到 Llama 怪症狀時無計可施） |
| 5 | **Build 過程吃 Node.js + uv + Python 3.11 + 70+ 內建 tool 套件** — 用不到但拔不掉 | 中 |
| 6 | **9 次 deploy 才跑起來**：`OPENAI_API_KEY` vs `NVIDIA_API_KEY`、`gateway start` vs `run`、SOUL.md vs config personality、env 引號、MCP env scrubbing、xz-utils — 全部都是 docs 沒寫的踩雷 | 中（後續升版可能再遇） |
| 7 | **Llama 格式控制無解** — 換不換 Hermes 都會擠成一行；但 Hermes 加了個「LLM 看不到的層」讓 debug 變難 | 中 |
| 8 | **Skill / memory 默認設計衝擊使用模式** — Hermes 預設 prompt 一直叫 LLM「載 skill / 寫 memory」，跟我們 single-purpose 設計衝突 | 小（已用 `guard_agent_created: true` 緩解） |
| 9 | **Token 成本可能上升** — Hermes 每訊息會做「scan available skills」之類額外 LLM 思考（量化待 R2 sidecar 跑幾天才知） | 待量化 |
| 10 | **140K LOC upstream** — 升版表現會變、調試靠 upstream issues / source code reading | 中 |

### 中性

- 學會 Hermes + MCP 的**學習價值已經拿到**，與最終要不要 keep 是兩件事
- **未來 migration mr_agent / news_digest 是否值得**：要看你想不想統一框架。news_agent 七天觀察期過了沒大問題再評估
- **Hermes 的「跨平台/跨後端/skill 自學」這些訴求** — 對你目前「single-user / single-Telegram / 一台 1GB Linode」的場景**用不到**；對團隊 / 多端使用者場景**很值錢**

### 一句話總結

> Hermes 是給「需要跨平台、跨後端、有預算砸資源換功能」的場景設計的。我們的場景剛好相反（單機、單一 bot、資源吃緊）。**對這次的 news_agent，技術上能成、實務上略殺雞用牛刀**。但學習價值跟未來統一框架的可能性是真實的，所以不算白做。

---

## 11. 文件導覽（本資料夾）

| 檔 | 用途 | 與本檔關係 |
|---|---|---|
| [README.md](./README.md) | 總覽、決策背景 | 上層 |
| [task-checklist.md](./task-checklist.md) | 7 phase 任務清單 | Phase 1–3 已完成、4–6 未做 |
| [feature-parity.md](./feature-parity.md) | A–G 對照表 + R1–R8 阻塞風險 | 本檔 §6 §8 是其執行後的快照 |
| [runbook.md](./runbook.md) | SSH 指令清單 | 已執行完 |
| [validation-scripts.md](./validation-scripts.md) | R1/R2/R6 測試腳本 | 部分隨 deploy 跑了，待補正式記錄 |
| [test-plan.md](./test-plan.md) | 完整測試骨架 | 未填 |
| **[current-state.md](./current-state.md)** | **本檔：現況快照** | — |
