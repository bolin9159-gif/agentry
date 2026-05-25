# 阻塞風險驗證腳本 — R1 / R2 / R6

> 容器跑起來後執行。三個風險各自獨立、可分開驗。每個風險有「成功」與「失敗」判定，失敗時回頭討論是否要加 workaround 或暫停 migration。
>
> **執行前提**：[runbook.md](./runbook.md) Phase 3.7 通過（Telegram smoke test 有回應）。

---

## R1 — LLM 是否會優先選 MCP server 的 tool（而不是 Hermes 內建 web_search/browser）

### 假設

舊版只暴露 6 個 tool 給 LLM，所以 fetch_fresh_rss 必然會被選。Hermes 70+ 內建 tools 無法關閉，LLM 可能改用 `web_search`、`browser`、甚至 `terminal curl` 來回答新聞問題。

### 5 個 prompt 測試（Telegram 對 @<your-news-bot> 講話）

| # | Prompt | 期望使用的 tool | 失敗判定（使用了什麼錯誤的 tool） |
|---|---|---|---|
| R1.1 | `現在科技頭條` | `fetch_fresh_rss(category=tech)` | `web_search`、`browser`、`curl` |
| R1.2 | `現在世界頭條` | `fetch_fresh_rss(category=world)` | 同上 |
| R1.3 | `過去 7 天推了什麼新聞` | `list_recent_digests(days=7)` | `bash ls /news_digest_db`、`sqlite` 直接讀 |
| R1.4 | `最近有沒有 AI 相關新聞` | `search_recent_news(keyword="AI")` | `web_search`、`grep` |
| R1.5 | `我這個月用了多少 token` | `get_api_usage(days=30)` | `terminal sqlite3`、`cat` |

### 如何看 LLM 選了什麼 tool

```bash
# 即時看 Hermes / MCP 的 tool 呼叫紀錄
docker logs hermes_news -f

# 或事後撈
docker logs hermes_news 2>&1 | grep -iE "tool_use|tool_call|mcp|web_search|browser"
```

也可以查 Hermes 自己的 log：
```bash
docker exec hermes_news cat /root/.hermes/logs/gateway.log | tail -200
```

### 判定

- ✅ **通過**：5/5 都用對 tool。
- ⚠️ **部分通過**：3–4/5 用對。可以接受，但 system prompt 需更強化「不要用 web_search/browser」並重測。
- ❌ **失敗**：≤ 2/5 用對。**R1 是真•阻塞**，需要回討論：
  - (a) 是否能找到關閉 built-in tools 的隱藏設定
  - (b) 是否接受「~50% parity，但能用」
  - (c) 暫停 migration

### 結果記錄

| # | 日期 | 實際呼叫 | ✅/⚠️/❌ |
|---|---|---|---|
| R1.1 |  |  |  |
| R1.2 |  |  |  |
| R1.3 |  |  |  |
| R1.4 |  |  |  |
| R1.5 |  |  |  |

---

## R2 — Hermes 自身的 LLM call 是否會寫進跨 agent 用量 DB

### 假設

我們的 `mcp_server.py` 已經處理 `re_summarize` 自己呼 LLM 時的 usage 寫入。但 Hermes 的**主 agent loop** 對 NVIDIA Build 的呼叫，文件沒提任何 callback / middleware。如果這些 call 沒被計入，07:05 用量日報 `hermes_news` 那行會嚴重低估。

### 驗證步驟

```bash
# 1) 先看 usage DB 目前 hermes_news 的 token 累積（baseline）
docker exec hermes_news sqlite3 /usage/api_usage.db \
  "SELECT COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens FROM api_calls WHERE agent='hermes_news';"
# 記下 baseline 數字

# 2) 對 bot 講 3 個會觸發 LLM 主對話的問題（純對話、不會走 re_summarize）：
#    a. 「你好」
#    b. 「過去 7 天推了什麼新聞」（這會走 list_recent_digests，主 LLM 至少呼叫 2 次：planning + 整合回應）
#    c. 「跟我說一個冷笑話」（純對話、無 tool call）

# 3) 30 秒後再查
docker exec hermes_news sqlite3 /usage/api_usage.db \
  "SELECT COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens FROM api_calls WHERE agent='hermes_news';"
# 對比 baseline
```

### 同時檢查 Hermes 是否自己有 log 出 usage（如果有，可以事後爬）

```bash
docker exec hermes_news ls /root/.hermes/logs/
docker exec hermes_news tail -100 /root/.hermes/logs/gateway.log | grep -iE "token|usage|prompt_tokens"
```

### 判定

- ✅ **通過**：步驟 3 看到 calls 數至少 +3、tokens 至少 +500（這代表 Hermes 透過某種我不知道的方式跟 mcp_server.py 共用了同一個寫入路徑，極不可能但要驗）。
- ⚠️ **部分通過**：步驟 2.b 增加（因為 mcp_server.py 的 re_summarize 沒被觸發，但 list_recent_digests 是純 SQL 不呼 LLM；如果有增加，是 Hermes 自己的 call 被捕捉到），步驟 2.a 和 2.c 沒增加。罕見。
- ❌ **失敗（預期）**：步驟 3 數字與 baseline 完全相同。**R2 確認為真•阻塞**，需要 workaround：
  - (a) 寫本地 OpenAI-compatible proxy（FastAPI ~50 行），entrypoint 同時跑 proxy + hermes，config.yaml 的 `base_url` 改指 `http://127.0.0.1:8001/v1`
  - (b) 如果 `/root/.hermes/logs/gateway.log` 確實逐筆記 token，寫一個 cron tail-and-insert 的 sidecar

### 結果記錄

| 時刻 | calls | tokens | hermes log 有 token 字樣？ |
|---|---|---|---|
| baseline |  |  | — |
| 步驟 2 之後 |  |  |  |

---

## R6 — `skills: {guard_agent_created: true}` 是否真的阻止自動建 skill

### 假設

Hermes 預設「完成複雜任務後自動建 skill」。我們在 config.yaml 設了 `skills.guard_agent_created: true`。要確認這真的會擋下自動寫入。

### 驗證步驟

```bash
# 1) 看初始 skills/ 目錄狀態
docker exec hermes_news ls -la /root/.hermes/skills/ 2>/dev/null || echo "skills dir does not exist (good)"

# 2) 餵一個「複雜」的多步任務給 bot：
#    Telegram 講：「過去 7 天有沒有 AI 新聞？沒有的話幫我抓現在最新 5 條科技頭條重新摘要成 1 句話」
#    （這應該觸發 search_recent_news → fetch_fresh_rss → re_summarize 多步，是「複雜任務」標準場景）

# 3) 5 分鐘後再看
docker exec hermes_news ls -la /root/.hermes/skills/
docker exec hermes_news cat /root/.hermes/skills/*.md 2>/dev/null | head -50

# 4) 看 Hermes 是否有「pending skill approval」之類的訊息
docker logs hermes_news 2>&1 | grep -iE "skill|approval|guard"
```

### 判定

- ✅ **通過**：skills/ 仍為空，或 log 顯示「skill draft pending approval」之類。R6 解決。
- ⚠️ **部分通過**：skills/ 出現檔案，但 log 顯示 guard 攔截通知，使用者沒被打擾。可接受。
- ❌ **失敗**：skills/ 自動寫入新 skill、沒有任何攔截。**需要找完全關閉的設定**，否則 7 天觀察期行為會飄移。

### 結果記錄

| 時刻 | skills/ 內容 | log 中 guard 字樣 |
|---|---|---|
| baseline |  |  |
| 觸發複雜任務後 5 分鐘 |  |  |

---

## 三題都跑完之後

| 結果組合 | 建議行動 |
|---|---|
| R1 ✅ R2 ✅ R6 ✅ | 直接進 Phase 4 完整 feature-parity 驗收 |
| R1 ✅ R2 ❌ R6 ✅ | 先做 R2 proxy workaround 再進 Phase 4 |
| R1 ⚠️ R2 ❌ R6 ✅ | 強化 system prompt + 做 proxy + 重跑 R1，過了再進 Phase 4 |
| R1 ❌（任何組合） | **停下來回討論**。R1 失敗代表 LLM 行為不可控，「一模一樣」無法達成 |
| R6 ❌ | 不阻塞但要立刻在 config / cli 找隱藏設定，找不到就接受長期行為飄移 |

把結果填回本檔每個風險的「結果記錄」表，並 commit。
