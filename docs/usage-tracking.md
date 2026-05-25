# 系統功能：API 用量追蹤 + 每日 7AM 報告

> **這是跨 agent 的基礎建設**，不屬於單一 agent。每個用到 LLM 的 agent 都會把每次 API 呼叫的 token 數寫進共享 SQLite。news_digest 每天 07:05 把過去 7 天統計推 Telegram。
>
> **不是真的「剩餘額度」查詢**：NVIDIA Build 沒公開這個 API。我們只能追蹤「自己花了多少」，剩餘要去 https://build.nvidia.com/ dashboard 看。

---

## 1. 為什麼需要

| 問題 | 答案 |
|---|---|
| NVIDIA dashboard 顯示什麼 | Rate limit（如 40 rpm）+ 帳號 tier，**通常不顯示「剩 N tokens」** |
| Free developer tier 有月度上限嗎 | NVIDIA 沒公開明確值，社群觀察通常是 unmetered or 非常寬鬆 |
| 我們的需求 | 想知道「**今天花了多少**」「**這個月哪個 agent 最吃 token**」「**異常爆量及早發現**」 |
| 解法 | 自己累計，每次 LLM 呼叫的 response.usage 抓下來寫共享 DB |

---

## 2. 架構

```
┌──────────────┐  ┌──────────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│ news_digest  │  │ english_learner  │  │ mr_reviewer  │  │  mr_agent    │  │  news_agent  │
│              │  │                  │  │              │  │              │  │              │
│ llm_client   │  │  llm_client      │  │  llm_client  │  │  llm_client  │  │  llm_client  │
│   .chat()    │  │    .chat()       │  │    .chat()   │  │    .chat()   │  │    .chat()   │
└──────┬───────┘  └────────┬─────────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘
       │                   │                   │                 │                 │
       │ usage_tracker.log_call(agent, model, usage_dict, duration_ms, succeeded, error)
       │                   │                   │                 │                 │
       └───────────────────┴───────────────────┴─────────────────┴─────────────────┘
                                            ↓
                            docker volume: api_usage_data
                                            ↓
                            /usage/api_usage.db   (SQLite WAL)
                                            ↑
              ┌──────────────────────────────┴───────────────────────────────┐
              │                                                              │
       news_digest cron 07:05                            mr_agent / news_agent
       daily_usage_report() →                              tool: get_api_usage
       Telegram 推報告                                     ←  使用者問問題時
```

每個 agent 的 `llm_client.py` 都會 import `usage_tracker`，每次 `chat()` 結束（不論成功失敗）寫一筆。

---

## 3. SQLite Schema

```sql
CREATE TABLE api_calls (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                TEXT NOT NULL,         -- ISO datetime, UTC
    agent             TEXT NOT NULL,         -- "news_digest" / "english_learner" / ...
    model             TEXT,                  -- "meta/llama-3.3-70b-instruct" etc.
    prompt_tokens     INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_tokens      INTEGER DEFAULT 0,
    duration_ms       INTEGER,
    succeeded         INTEGER DEFAULT 1,     -- 0 = failed
    error             TEXT                   -- 例外類型 + 前 200 字
);

CREATE INDEX idx_ts    ON api_calls(ts);
CREATE INDEX idx_agent ON api_calls(agent);

PRAGMA journal_mode = WAL;   -- 多容器同時寫入
```

---

## 4. 函式清單（`usage_tracker.py`）

這個模組**每個 agent 各有一份相同的副本**（位於 `agents/<agent>/usage_tracker.py`），共寫一份 DB。

| 函式 | 簽名 | 作用 |
|---|---|---|
| `init()` | `() -> None` | 建表 + 開 WAL mode。容器啟動時呼叫一次 |
| `log_call(agent, model, usage, duration_ms, succeeded=True, error=None)` | `(str, str, dict\|None, int, bool, str\|None) -> None` | 寫一筆紀錄。**永遠不會拋例外**（失敗只 log warning） |
| `stats(days=7)` | `(int) -> dict` | 聚合過去 N 天，回 `{days, overall, by_agent, error?}` |
| `format_summary(stats_data, detailed=True)` | `(dict, bool) -> str` | 渲染成 Telegram 用的 markdown |

### `stats()` 回傳結構

```json
{
    "days": 7,
    "overall": {
        "calls":     17,
        "in_tk":     20440,
        "out_tk":    12511,
        "total_tk":  32951,
        "failures":  0
    },
    "by_agent": [
        {"agent": "english_learner", "calls": 8, "total_tk": 18230, ...},
        {"agent": "news_digest",     "calls": 6, "total_tk": 9821, ...},
        ...
    ]
}
```

### `format_summary()` 兩種模式

**簡潔（detailed=False）**：
```
📊 過去 7 天 API 用量
• 總 tokens：32,951
• 呼叫次數：17（失敗 0）

NVIDIA dashboard：https://build.nvidia.com/
```

**詳細（detailed=True）**：
```
📊 過去 7 天 API 用量
• 總 tokens：32,951
• 呼叫次數：17（失敗 0）

📋 分 agent 明細：
• english_learner：18,230 tokens / 8 calls
• news_digest：9,821 tokens / 6 calls
• mr_agent：3,200 tokens / 2 calls
• news_agent：1,700 tokens / 1 calls

（自累計；確切剩餘額度請看 https://build.nvidia.com/）
```

控制：`USAGE_REPORT_DETAILED=true|false` env。

---

## 5. LLM 工具暴露

這個 stats 也包裝成 **LLM 可呼叫的工具**（給 mr_agent 和 news_agent 用）：

### 工具：`get_api_usage(days: int = 7) -> dict`

| 參數 | 預設 | 說明 |
|---|---|---|
| `days` | 7 | 統計區間（強制 `int()` 轉型避免 Llama 傳字串） |

回傳同 `stats()`。LLM 拿到 dict 後自己組成人類可讀的答覆。

對應的 OpenAI function-call schema：
```json
{
    "type": "function",
    "function": {
        "name": "get_api_usage",
        "description": "Show NVIDIA Build API usage tracked locally for the past N days...",
        "parameters": {
            "type": "object",
            "properties": {"days": {"type": "integer", "default": 7}}
        }
    }
}
```

**兩個 agent 都有這個工具**：
- `@<your-mr-bot>` → 「我這週用多少 token」→ 觸發
- `@<your-news-bot>` → 同上

---

## 6. 每日 07:05 自動 Telegram 報告

實作位置：**news_digest container**（不另開 container）。

### `news_digest/main.py` 內：

```python
scheduler.add_job(
    daily_usage_report,
    CronTrigger.from_crontab(USAGE_REPORT_CRON, timezone=tz),
    id="daily_usage_report", max_instances=1, coalesce=True,
)
```

`daily_usage_report()`：
1. 讀 `USAGE_REPORT_DAYS`（預設 7）
2. 讀 `USAGE_REPORT_DETAILED`（預設 true）
3. 呼叫 `usage_tracker.stats(days)`
4. `usage_tracker.format_summary(data, detailed)`
5. `TelegramSender().send(msg)`（推 @<TestBot>）

### 時間軸

| Asia/Taipei | 觸發 | 內容 |
|---|---|---|
| **05:00** | english_learner cron | 🎓 今日課程已就緒 |
| **07:00** | news_digest cron | 📰 每日新聞 3+3 |
| **07:05** | news_digest cron | 📊 過去 7 天 API 用量 |

---

## 7. 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `USAGE_DB_PATH` | `/usage/api_usage.db` | 共享 volume 內路徑 |
| `AGENT_NAME` | （各 agent 不同）| 寫入紀錄時的 agent 標籤 |
| `USAGE_REPORT_CRON` | `5 7 * * *` | 何時推報告（Asia/Taipei） |
| `USAGE_REPORT_DAYS` | `7` | 統計區間 |
| `USAGE_REPORT_DETAILED` | `true` | true=分 agent 明細、false=只總計 |

---

## 8. Docker 整合

### 共享 volume

```yaml
volumes:
  api_usage_data:
```

### 每個 LLM agent 都 mount 它

```yaml
services:
  news_digest:
    volumes:
      - news_digest_data:/data
      - api_usage_data:/usage    # ← 共享
    environment:
      AGENT_NAME: news_digest
      USAGE_DB_PATH: /usage/api_usage.db

  english_learner: (同上，AGENT_NAME 改)
  mr_reviewer:     (同上)
  mr_agent:        (同上)
  news_agent:      (同上)
```

---

## 9. 並發安全

5 個容器同時寫一個 SQLite，靠：
- **WAL mode**（`init()` 設）：允許多 writer 與 reader 並存
- **timeout=10**（連線開啟時）：寫鎖等待最多 10 秒
- **try/except** 包住所有寫入：壞了不影響呼叫端
- **best-effort**：log_call 失敗只 log warning，不重試（避免阻塞 LLM 呼叫）

實測下用量小、衝突極少。若未來改成高頻、可換 PostgreSQL 或加 outbox pattern。

---

## 10. 已知限制 / 不適用的場景

| 限制 | 影響 |
|---|---|
| **看不到 NVIDIA 端的「剩餘」** | 只能算自己花的；剩餘要 dashboard 看 |
| **沒用 LLM 的 agent 不會出現在統計** | 例如 nginx、cloudflared 永遠 0 calls |
| **失敗的呼叫 tokens=0** | 因為 NVIDIA 沒回 usage，會計入 failures count |
| **單純錯誤的 sleep / retry 不算 tokens** | retry 內如果根本連到 server，tokens 為 0 |
| **跨月份統計需 `days=30+`** | 沒有「本月（1 號起）」直接函式，傳大數 days 自己 trim |

---

## 11. 怎麼擴充

### 加「警戒線」自動警示

在 `daily_usage_report()` 後加：
```python
data = usage_tracker.stats(days=30)
monthly = data["overall"]["total_tk"]
threshold = int(os.environ.get("USAGE_ALERT_THRESHOLD", "800000"))
if monthly > threshold:
    TelegramSender().send(f"⚠️ 本月已用 {monthly:,} tokens > {threshold:,}")
```

### 換成「本月（1 號到今天）」窗口

```python
from datetime import datetime
month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0).isoformat()
# 改寫 stats() 的 SQL：WHERE ts >= month_start
```

### 加 cost 估算

```python
# 假設 Llama 3.3 70B on NVIDIA Build = $0 / 1M tokens (free tier)
# 切到 Gemini 3 Flash 後 = $0.10 / 1M input, $0.40 / 1M output
in_cost = data["overall"]["in_tk"] / 1_000_000 * 0.10
out_cost = data["overall"]["out_tk"] / 1_000_000 * 0.40
```

### 改成 PostgreSQL（高併發）

把 `_conn()` 改用 psycopg。schema 兼容。

---

## 12. 速查表

**手動查看現有統計**：
```bash
docker exec nemoclaw_news_digest python -c "
import usage_tracker
print(usage_tracker.format_summary(usage_tracker.stats(7)))
"
```

**手動觸發每日報告**：
```bash
docker exec nemoclaw_news_digest python -c "
from main import daily_usage_report
daily_usage_report()
"
```

**看原始紀錄**：
```bash
docker exec nemoclaw_news_digest python -c "
import sqlite3
c = sqlite3.connect('/usage/api_usage.db')
for r in c.execute('SELECT ts, agent, total_tokens FROM api_calls ORDER BY id DESC LIMIT 20'):
    print(r)
"
```

**重設**（極端情況）：
```bash
docker compose down
docker volume rm agents_api_usage_data
docker compose up -d
# 各 agent 啟動時 usage_tracker.init() 會重建空表
```
