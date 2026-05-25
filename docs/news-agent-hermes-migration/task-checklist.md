# 任務清單

> 按時序排列。每個 phase 必須在前一個 phase 完成後才能進。
>
> `[ ]` = 未做、`[x]` = 已完成、`[~]` = 進行中、`[!]` = 卡關或跳過

---

## Phase 0 — 行前準備（**不會影響線上服務**）

- [x] **0.1** 把本資料夾 commit 到 git（這份計畫本身要有版本控制）
- [x] **0.2** 文件研究完成（見 [feature-parity.md](./feature-parity.md) 阻塞風險章節 R1–R8）。
  - 確認：Hermes 自訂 tool **只能用 MCP server**（沒有 native Python plugin）
  - 確認：NVIDIA Build 透過 `~/.hermes/config.yaml` 的 `base_url` + `OPENAI_API_KEY` env 接
  - 確認：`TELEGRAM_BOT_TOKEN` + `TELEGRAM_ALLOWED_USERS` 在 `~/.hermes/.env`；長輪詢預設
  - 確認：`agent.max_turns` 預設 90、`tool_output.max_bytes` 預設 50000、`skills.guard_agent_created` 可關自動 skill
  - **未解**：R1（無法關閉 70+ 內建 tools）、R2（無 LLM usage callback）— 待 Phase 0.3 確認
- [x] **0.4** feature-parity「舊版實際行為」欄位已對照 commit `6974194` 程式碼校正（修正 B2 範例數 6→7、補上 H 章節 volume/env 細節）
- [ ] **0.3** 在本機（Windows）試跑一次 Hermes 最小範例：
  - 用 `curl ... install.sh | bash` 安裝
  - `hermes config set model openai/test-model`、設一個假的 base_url 看 config 寫到哪
  - **驗證 R1**：寫一個最簡 MCP server 接上，問 LLM 一個本來可以用 `web_search` 解決的問題，看它會不會優先選 MCP server 的 tool
  - **驗證 R2**：找看看有沒有 `~/.hermes/logs/` 把每次 LLM call 的 token 用量寫進去；或試試把 base_url 指向 local proxy 攔截
  - **驗證 R6**：用 `skills: {guard_agent_created: true}` 看是否真的不會自動建 skill
  - 量測 RAM 與 token 用量（一輪對話消耗多少）

> ⚠️ 如果 R1 / R2 在 Phase 0.3 確認無解，**必須回到使用者討論**，不要直接進 Phase 1。

## Phase 1 — 線上備份 + 清場（**會中斷服務**）

> ⚠️ 過了這個 phase，`@<your-news-bot>` 在 Hermes 版上線前都不能回應。

- [ ] **1.1** SSH 到 Linode，把 news_agent 的 SQLite DB 與 `.env` 拉回本機備份
  ```bash
  # 在本機
  scp root@<linode-ip>:/var/lib/docker/volumes/agents_news_agent_data/_data/*.db ./backup/
  scp root@<linode-ip>:/root/agents/.env ./backup/news_agent.env.bak
  ```
- [ ] **1.2** 確認備份檔可開啟（`sqlite3 news_agent.db .tables`）
- [ ] **1.3** 把 SQLite 內容導出成 JSON 一份（即使 Hermes 不直接讀，也方便日後查舊對話）
- [ ] **1.4** 停容器：`docker stop nemoclaw_news_agent`
- [ ] **1.5** 移除容器：`docker rm nemoclaw_news_agent`
- [ ] **1.6** 移除 image：`docker rmi agents-news_agent`（image 名以實際 `docker images` 查到的為準）
- [ ] **1.7** 確認 RAM 釋放：`free -h` 應比刪除前多出 ~80–100 MB
- [ ] **1.8** Telegram 對 bot 講一句話，確認**沒有任何回應**（驗證真的下線了）

## Phase 2 — 本地開發 Hermes 版

> Hermes + 我們自己的 MCP server **兩個 process**。最簡架構：同一個容器內跑兩個 process（用 supervisord），或拆兩個容器（compose service 互連）。

### 2A. MCP server（包 6 個 tool）

- [ ] **2A.1** 新建 `agents/news_agent_hermes_mcp/`（與舊 `agents/news_agent/` 並存）
- [ ] **2A.2** 用 Python `mcp` SDK 寫 stdio MCP server
- [ ] **2A.3** 移植 6 個 tool（直接從 `agents/news_agent/tools.py` 抄過來，改成 MCP tool 註冊形式）：
  - `list_recent_digests`、`search_recent_news`、`fetch_fresh_rss`、`re_summarize`、`list_sources`、`get_api_usage`
  - **回傳資料結構必須與舊版逐欄位相同**（feature-parity §E）
- [ ] **2A.4** `re_summarize` 內部呼叫 LLM 時，**必須寫 usage tracker**（解 R2 一半）
- [ ] **2A.5** 共掛 volume：`news_digest_data:/news_digest_db:ro` + `api_usage_data:/usage`
- [ ] **2A.6** `Dockerfile` + `requirements.txt`

### 2B. Hermes runtime

- [ ] **2B.1** 新建 `agents/news_agent_hermes/`
- [ ] **2B.2** `Dockerfile` base image 安裝 Hermes（`install.sh`）
- [ ] **2B.3** 寫 `~/.hermes/config.yaml`：
  - `base_url: https://integrate.api.nvidia.com/v1`
  - `model: meta/llama-3.3-70b-instruct`
  - `agent: {max_turns: 8}`
  - `tool_output: {max_bytes: 6000}`
  - `skills: {guard_agent_created: true}`（解 R6）
  - `mcp_servers: {news_agent_mcp: {command: "...", args: [...]}}` 接 2A 的 server
- [ ] **2B.4** 寫 `~/.hermes/.env`：
  - `OPENAI_API_KEY=<NVIDIA Build key>`
  - `TELEGRAM_BOT_TOKEN=<舊 NEWS_AGENT_TELEGRAM_BOT_TOKEN>`
  - `TELEGRAM_ALLOWED_USERS=<舊 AGENT_OWNER_CHAT_ID>`（私訊時 chat_id == user_id）
- [ ] **2B.5** system prompt 加強指示「只能用 news_* 工具，不要用 web_search / browser / terminal」（緩解 R1）
- [ ] **2B.6** 自動執行 BotFather setcommands（或手動一次）寫入 `/help` `/reset`

### 2C. 解 R2（usage tracker）

- [ ] **2C.1** 評估 Phase 0.3 的結論決定方案：
  - 方案 A：寫本地 OpenAI-compatible proxy（FastAPI ~50 行），base_url 指向它，proxy 轉發 NVIDIA Build 並 log 到 usage DB
  - 方案 B：解析 `~/.hermes/logs/` 事後撈
- [ ] **2C.2** 實作選定方案

### 2D. docker-compose 編排

- [ ] **2D.1** 決定 1 容器（supervisord 跑 Hermes + MCP）vs 2 容器（兩個 service 用 IPC 互連）
- [ ] **2D.2** 編輯 `agents/docker-compose.yml`：移除 `news_agent` service block，新增 Hermes 版（容器名沿用 `nemoclaw_news_agent`）
- [ ] **2D.3** `mem_limit` 從 `200m` 調到 `300m`（Hermes 加 MCP 估計需要）

## Phase 3 — 部署到 Linode

- [ ] **3.1** push 到 GitLab
- [ ] **3.2** Linode 上 `git pull`
- [ ] **3.3** `docker compose build news_agent`
- [ ] **3.4** `docker compose up -d news_agent`
- [ ] **3.5** `docker logs nemoclaw_news_agent -f` 看啟動 log 是否正常
- [ ] **3.6** `docker stats --no-stream nemoclaw_news_agent` 確認 RAM ≤ 250 MB
- [ ] **3.7** Telegram 對 bot 講「/help」確認回應正常

## Phase 4 — 功能對照驗收

依照 [feature-parity.md](./feature-parity.md) 逐項打勾。任何不通過項目 → 開 issue → 修 → 再驗。

## Phase 5 — 測試（按 test-plan.md）

依照 [test-plan.md](./test-plan.md) 跑完所有測試案例並記錄結果。

## Phase 6 — 觀察期 + 收尾

- [ ] **6.1** 連續觀察 7 天：
  - 每天看 `docker stats`、`docker logs`
  - 每天比對 07:05 用量日報是否包含 news_agent
  - 任何 OOM / crash / 對話異常 → 記錄到 test-plan.md「事後追加觀察」
- [ ] **6.2** 7 天無事 → 刪除本機備份的舊 DB？（**建議保留至少 30 天**）
- [ ] **6.3** 更新 [docs/architecture-overview.md](../architecture-overview.md)：
  - 第 6 節「強 agent 在新元件之上又多了什麼」改寫，指出 news_agent 改成 Hermes 後不再走自寫 ReAct loop
  - 第 8 節文件索引加入本資料夾
- [ ] **6.4** 更新 [docs/agent-news.md](../agent-news.md)：news_agent 章節整段重寫
- [ ] **6.5** 移除 `agents/news_agent/` 舊目錄（git 仍有歷史可查）

## Rollback 緊急程序

若 Phase 3 之後發現 Hermes 版有嚴重問題、又無法在合理時間內修好：

1. Linode：`docker stop nemoclaw_news_agent && docker rm nemoclaw_news_agent`
2. 本機 git：`git checkout <last-known-good-commit> -- agents/news_agent agents/docker-compose.yml`
3. Linode：`git pull && docker compose build news_agent && docker compose up -d news_agent`
4. 把備份的 `.db` 還原到 volume
5. Telegram 驗證舊版恢復

預計 rollback 時間：**15–30 分鐘**（前提是備份完整且 git 歷史沒被動）。
