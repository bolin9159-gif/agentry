# news_agent → Hermes 遷移專案

> **目標**：把現有 `nemoclaw_news_agent`（自寫強 agent）改用 [Nous Research Hermes Agent](https://github.com/nousresearch/hermes-agent) 框架重新實作，**功能必須與舊版一模一樣**。
>
> **狀態**：規劃中（尚未開始實作）
>
> **建立日期**：2026-05-21

---

## 文件導覽

| 檔案 | 用途 |
|---|---|
| [README.md](./README.md) | 本文：總覽、決策背景、文件導覽 |
| **[current-state.md](./current-state.md)** | **deploy 之後的現況快照：實際結構、與舊 news_agent 的全面對照、7 個 commit 修了什麼** |
| [task-checklist.md](./task-checklist.md) | 任務清單（按時序）+ 完成度追蹤 |
| [feature-parity.md](./feature-parity.md) | 「一模一樣」的功能對照表（migration 的 acceptance criteria） |
| [runbook.md](./runbook.md) | Phase 1 / 3 在 Linode 上的 SSH 指令清單（逐段貼）|
| [validation-scripts.md](./validation-scripts.md) | Phase 3.7 通過後跑的 R1 / R2 / R6 驗證腳本 |
| [test-plan.md](./test-plan.md) | 完整 feature-parity 測試（**預留待填**） |

---

## 為什麼要做

詳細分析見 [docs/architecture-overview.md](../architecture-overview.md) 與本資料夾外的討論記錄。一句話總結：

- `news_agent` 是強 agent（Telegram 對話 + tool-call ReAct loop + conversation memory），訴求與 Hermes 完全對齊
- 現在自寫了 ReAct loop、重複工具呼叫偵測、強制型別轉換等 ~200–300 行框架層程式碼；用 Hermes 可以省下這些
- Hermes 內建跨 session 記憶（FTS5 + LLM 摘要）、多平台 messaging gateway，未來擴充門檻低

## 為什麼不一起改 news_digest

`news_digest` 是純 cron pipeline（不需要 agent loop / skill 學習 / 對話記憶），改成 Hermes 會：token 用量上升、可預測性下降、RAM 占用變大、去重正確性下降。Agent 化是反向優化，本次**不動**。

## 主要硬約束

1. **1 GB Linode 容量**：目前 7 個容器已經塞滿；Hermes runtime + MCP server 預估 ~200–300 MB，要先騰空間（**本次計畫採「先刪舊再上新」**）
2. **NVIDIA Build API**：沿用，Hermes 支援自訂 endpoint（`base_url` + `OPENAI_API_KEY` env）
3. **跨 agent 用量追蹤**：舊版會寫入 shared usage tracker；新版必須一樣會寫，否則 07:05 用量日報會失準 — 🚧 **見 Phase 0 風險 R2**
4. **Telegram bot**：沿用 `@<your-news-bot>`，不換 token；ACL 從 chat_id 改用 Telegram user ID（私訊兩者同值）

## Phase 0 研究發現的阻塞風險

> 詳見 [feature-parity.md](./feature-parity.md) 「阻塞風險」章節 R1–R8。

最關鍵 3 個：

| 編號 | 風險 | 嚴重度 |
|---|---|---|
| **R1** | Hermes 70+ 內建 tools 無法關閉，LLM 可能不選我們的 6 個 tool（改用 web_search / browser / terminal） | 🔴 高 |
| **R2** | Hermes 沒有公開的 LLM call usage callback，跨 agent 用量追蹤可能斷 | 🔴 高 |
| **R6** | Hermes 預設自動建 skill，行為會隨時間飄移（違反「一模一樣」） | 🟡 中（可用 `guard_agent_created: true` 緩解） |

**R1 + R2 必須在 Phase 0.3（本機試裝）解掉或確認可用 workaround，否則應暫停 migration**。

工具實作架構：Hermes 只支援 **MCP server** 當外部 tool（沒有 native Python plugin），所以 6 個 tool 要包成一個 MCP server，跟 Hermes 並行跑（Phase 2 主要工作量）。

## 風險最高的決策：先刪舊再上新

使用者已授權**先刪除線上 `nemoclaw_news_agent` container + image**（為了騰 RAM）。代價是 migration 期間 `@<your-news-bot>` **完全無法回應**，且若 Hermes 版部署失敗，需要從本地 `git checkout` 重 build 舊版才能 rollback。

→ 在 [task-checklist.md](./task-checklist.md) 的 Phase 1 之前，**必須先備份 SQLite 與 .env**，否則對話歷史 / Telegram offset 會永久遺失。

## 完成定義 (Definition of Done)

1. [feature-parity.md](./feature-parity.md) 全表 ✅
2. [test-plan.md](./test-plan.md) 所有測試案例通過並有結果記錄
3. Linode 上 `docker ps` 看到 `nemoclaw_news_agent`（Hermes 版）正常運行 ≥ 7 天無 OOM、無 crash
4. 跨 agent 用量日報（07:05）顯示 news_agent 用量被正確統計
5. 至少一輪「真實使用」場景（連續 5 個對話、含 tool call、含 `/reset`）行為與舊版完全一致
