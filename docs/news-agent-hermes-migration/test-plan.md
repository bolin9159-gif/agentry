# 測試計畫（骨架 — 預留待填）

> 本檔骨架先列「**該測什麼、怎麼測**」，實際結果在 Phase 5 執行時填入。
>
> 任何在測試中發現的新行為差異，**回頭加進 [feature-parity.md](./feature-parity.md)**，不要只記在這裡。

---

## 1. 測試目標

### 1.1 主目標

證明 Hermes 版 news_agent 在**使用者觀察得到的所有層面**與舊版一致。

### 1.2 次目標

- 量測 Hermes 版的 RAM / CPU / token 成本，做為日後是否要把 mr_agent 也搬過來的依據
- 找出 Hermes 框架的「**意料之外行為**」（例如 LLM 重複呼叫工具時的處理、long context 截斷策略），記錄到本檔 §5

### 1.3 不在範圍內

- 效能比較（Hermes 不可能比手寫快，這不是 migration 動機）
- 多平台 messaging（本次只啟用 Telegram）
- skill 學習 / 跨 session 記憶的「自動提升」效果（**這是未來實驗主題，不是本次驗收項**）

---

## 2. 測試環境

| 項目 | 設定 |
|---|---|
| 主機 | Linode Nanode 1 GB（與 production 同一台）|
| 容器 | `nemoclaw_news_agent`（Hermes 版） |
| Bot | `@<your-news-bot>`（沿用） |
| 對話帳號 | owner Telegram account |
| 比對基準 | git commit `6974194`（舊版 news_agent 的最後一次穩定 commit） |

> ⚠️ 本次測試在 production 環境跑（因為 1 GB 主機開不起第二份 stack）。代價：測試期間 bot 真的會回應你的訊息；好處：環境就是真實環境，沒有 staging vs prod 落差。

---

## 3. 測試案例（按 feature-parity.md 對應）

每個案例的記錄格式：

```
### TC-X.Y  <案例名稱>
- 對應 feature-parity 項目：A1 / B2 / ...
- 步驟：
- 預期：
- 實際：（執行時填）
- 結論：✅ / ❌ / ⚠️ 部分通過（執行時填）
- 備註：
```

### 3.1 Telegram 整合（對應 feature-parity §A）

- [ ] **TC-1.1** Long-polling 不開 port → 跑 `docker exec nemoclaw_news_agent netstat -tln`（或在 host 跑 `ss -tlnp`）
- [ ] **TC-1.2** Bot 帳號正確 → 對 `@<your-news-bot>` 講話有回應
- [ ] **TC-1.3** `/` 選單顯示 `/help` `/reset`
- [ ] **TC-1.4** 對話時看到 "typing..."
- [ ] **TC-1.5** 超長回應截斷 — 觸發方式：問「列出過去 30 天所有新聞標題」
- [ ] **TC-1.6** 拔網路 5 秒後恢復，bot 應繼續工作
- [ ] **TC-1.7** 容器重啟不重複處理舊訊息 — 步驟：講話 → `docker restart` → 確認舊訊息不被重跑

### 3.2 權限 / 對話控制（對應 §B）

- [ ] **TC-2.1** 非 owner 訊息被忽略 — 用備用 Telegram 帳號講話、應無回應、log 應有警告
- [ ] **TC-2.2** `/help` 與 `/start` 都回完整 HELP_TEXT（**逐字比對**舊版的 6 個範例）
- [ ] **TC-2.3** `/reset` 後對話歷史清空
- [ ] **TC-2.4** 純空白訊息不回

### 3.3 Agent loop 行為（對應 §C）

- [ ] **TC-3.1** 最大迭代數 8 — 觸發：問「先 fetch tech RSS，再 fetch world RSS，再 fetch tech 一次，再...」
- [ ] **TC-3.2** 重複工具呼叫偵測 — 觸發：問「重複查同樣的東西 10 次」，看是否觸發 fallback
- [ ] **TC-3.3** Tool result 截斷
- [ ] **TC-3.4** 多步回應結尾的 `_(N steps, M tool calls)_` 標記
- [ ] **TC-3.5** Agent crash 訊息格式（觸發方式：在 .env 暫時清掉 NVIDIA API key 看會不會回「⚠️ Agent 失敗：」）

### 3.4 對話記憶（對應 §D）

- [ ] **TC-4.1** 跨重啟記憶 — 講 3 句 → `docker restart` → 問「我剛講了什麼」
- [ ] **TC-4.2** 30 則歷史上限 — 連講 35 輪，第 36 輪問「第 1 輪我講什麼」應答不出
- [ ] **TC-4.3** Tool 訊息有被存進記憶（用 SQLite / Hermes memory 查詢驗證）

### 3.5 6 個 Tools 行為（對應 §E）— 黃金路徑

- [ ] **TC-5.1** `list_recent_digests`：問「過去 7 天推了幾則」
- [ ] **TC-5.2** `search_recent_news`：問「最近有沒有 AI 相關新聞」
- [ ] **TC-5.3** `fetch_fresh_rss tech`：問「現在科技頭條」
- [ ] **TC-5.4** `fetch_fresh_rss world`：問「現在世界頭條」
- [ ] **TC-5.5** `re_summarize`：貼一篇英文文章請 bot 重新摘要、再要求「給非技術背景讀者」
- [ ] **TC-5.6** `list_sources`：問「列出新聞來源」
- [ ] **TC-5.7** `get_api_usage`：問「我這個月用多少 token」

### 3.6 6 個 Tools 行為 — 邊界 / 失敗

- [ ] **TC-5.8** `fetch_fresh_rss` 來源 timeout — 故意斷該 host 網路，應降級不爆掉
- [ ] **TC-5.9** `search_recent_news` 找不到結果 — 找個確定沒有的關鍵字
- [ ] **TC-5.10** `re_summarize` 給空內容
- [ ] **TC-5.11** 跨工具的複合查詢：「過去 7 天有沒有 AI 新聞？沒有的話幫我抓現在最新的」（應觸發兩個 tool）

### 3.7 跨 agent 整合（對應 §F）

- [ ] **TC-6.1** 對話一次 → 查共用 usage DB → 應有新筆
- [ ] **TC-6.2** 隔天看 07:05 用量日報 → 應列出 news_agent
- [ ] **TC-6.3** `list_recent_digests` 讀到的數據與 `news_digest` 容器當天推送的相符

### 3.8 部署 / 運維（對應 §G）

- [ ] **TC-7.1** `docker ps` 看到容器名 `nemoclaw_news_agent`
- [ ] **TC-7.2** restart policy = `unless-stopped`
- [ ] **TC-7.3** `docker stats` 連續 24 小時 RAM 平均 ≤ 250 MB
- [ ] **TC-7.4** `docker stop` 10 秒內乾淨退出
- [ ] **TC-7.5** 1 GB Linode 整機 `free -h` 仍有 ≥ 100 MB 可用

---

## 4. 7 天觀察期記錄

| 日期 | RAM 平均 | RAM 峰值 | crash 次數 | OOM 次數 | 對話次數 | token 用量 | 事件 |
|---|---|---|---|---|---|---|---|
| Day 1 |  |  |  |  |  |  |  |
| Day 2 |  |  |  |  |  |  |  |
| Day 3 |  |  |  |  |  |  |  |
| Day 4 |  |  |  |  |  |  |  |
| Day 5 |  |  |  |  |  |  |  |
| Day 6 |  |  |  |  |  |  |  |
| Day 7 |  |  |  |  |  |  |  |

---

## 5. Hermes 的「意料之外行為」（執行時填）

> 任何發現的怪症狀、與文件不符的行為、或必須 workaround 的點都記在這。對未來決定要不要把 mr_agent 也搬過來會是關鍵資料。

| # | 發現日期 | 行為描述 | 影響 | workaround | 是否已回報上游 |
|---|---|---|---|---|---|
|   |  |  |  |  |  |

---

## 6. 測試總結（執行完才填）

- **通過率**：__ / __ 案例 ✅
- **無法達成 parity 的項目**：（列出 + 原因）
- **Token 成本比較**（每次對話平均）：舊版 __ tokens / Hermes 版 __ tokens
- **RAM 成本比較**：舊版 ~80 MB / Hermes 版 __ MB
- **整體建議**：✅ 上線正式取代舊版 / ⚠️ 上線但需追蹤 N 個已知問題 / ❌ rollback

---

## 7. 後續 / 衍生實驗

> 本次 migration 完成後，可以基於同一份 Hermes 環境延伸的實驗。**不在本次驗收範圍內**。

- [ ] 啟用 Hermes 的 skill 學習，觀察 N 週後是否真的能省 LLM token
- [ ] 啟用 Hermes 的跨 session 記憶（FTS5）並比較與舊版的「最近 30 則 history」哪個對話品質好
- [ ] 評估 mr_agent 是否值得照同樣模式 migrate
- [ ] 接 Discord / Slack 平台試試（同一份 Hermes 設定加 messaging gateway）
