# Agent: English Learner（每日英語學習）

> **狀態**：📋 規格設計階段，尚未實作。
> **目的**：每天自動產生 15 分鐘份量的英語學習內容，掛在 Cloudflare 網域上，Anki 卡片風 + 點擊回饋 + 間隔重複，從基礎程度推進到 TOEIC 600–800。

---

## 1. 設計目標

| 維度 | 目標 |
|---|---|
| 起點程度 | 基礎（TOEIC 400–500 估計） |
| 目標程度 | TOEIC 600–800（中級商務應用） |
| 每日時間 | 15 分鐘 |
| 互動程度 | 點擊回饋（Knew it / Didn't know） |
| 內容組織 | 主題式（每週一個主題） |
| 介面風格 | Anki 卡片翻牌 |
| 預計達標 | 約 6–12 個月（每天執行 + SRS） |

## 2. 學習設計原則（為什麼這樣做）

1. **間隔重複 (Spaced Repetition System, SRS)**：採用簡化版 SM-2 演算法，每張卡按答對表現決定下次出現時機
2. **主動回憶 (Active recall)**：先看英文 → 嘗試想中文 → 翻牌核對。**絕不**讓你被動讀
3. **可理解輸入 (Krashen i+1)**：每日新詞難度略高於目前掌握水平
4. **情境化詞彙 (Contextual learning)**：每個詞配主題情境句，不教孤立單字
5. **產出練習 (Production)**：每日 1–2 題完形填空或翻譯，逼你「用」而非「看」

## 3. 每日 15 分鐘流程

```
00:00 ─┬─ [3 min] 複習：到期的舊卡（SRS due cards，預估 5–8 張）
       │   ├─ 看英文 → 想中文 → 點「會了」or「沒會」
       │   └─ 後台更新 SRS 間隔
       │
00:03 ─┼─ [7 min] 新詞學習：今日新卡（5 張）
       │   ├─ 卡片正面：英文詞 + 音標 + 主題情境句
       │   ├─ 卡片背面：中文解釋 + 2 個例句
       │   └─ 點「會了」or「沒會」決定首次間隔
       │
00:10 ─┼─ [5 min] 練習活動（任選 2 項）
       │   ├─ 完形填空：今日新詞填空 ×2
       │   ├─ 句子翻譯：中→英 ×1
       │   └─ 選擇題：定義配對 ×3
       │
00:15 ─┴─ 結束：寫進 progress 表、隔日素材生成
```

## 4. 主題排程（12 週循環 → 6 個月一輪）

| 週 | 主題 | 範例詞彙 | TOEIC 對應 |
|---|---|---|---|
| 1 | 商務基礎：會議 | meeting, agenda, schedule, discuss | 400–600 |
| 2 | 商務基礎：電子郵件 | regarding, attached, reply, forward | 400–600 |
| 3 | 旅行：機場 | boarding, gate, delayed, baggage | 400–600 |
| 4 | 旅行：旅館 | reservation, check-in, amenity, confirm | 500–700 |
| 5 | 科技：電腦操作 | upload, install, software, glitch | 500–700 |
| 6 | 科技：AI 與資料 | algorithm, dataset, train, infer | 600–800 |
| 7 | 健康：醫療 | appointment, prescription, symptom, diagnose | 500–700 |
| 8 | 飲食與餐廳 | reservation, allergy, recommend, bill | 400–600 |
| 9 | 金融：銀行 | deposit, withdraw, transfer, statement | 500–700 |
| 10 | 金融：投資 | portfolio, dividend, volatile, risk | 600–800 |
| 11 | 工作：面試與履歷 | candidate, qualification, experience, offer | 600–800 |
| 12 | 工作：談判與報告 | proposal, deadline, leverage, outcome | 700+ |

**主題自動推進**：每週六或日結束時，agent 切到下一個主題。週一前生成新主題的詞彙池。

## 5. 資料庫設計（SQLite）

```sql
-- 詞彙卡片
CREATE TABLE vocab (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    word          TEXT NOT NULL UNIQUE,
    phonetic      TEXT,                       -- 音標 /məˈtɪərɪəl/
    part_of_speech TEXT,                      -- n. v. adj. ...
    definition_zh TEXT,
    example_en    TEXT,
    example_zh    TEXT,
    theme         TEXT,                       -- 對應第 4 節主題
    difficulty    INTEGER,                    -- 400 / 500 / 600 / 700 / 800
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 間隔重複狀態（每張卡一筆）
CREATE TABLE srs (
    vocab_id        INTEGER PRIMARY KEY REFERENCES vocab(id),
    ease            REAL DEFAULT 2.5,         -- SM-2 ease factor
    interval_days   INTEGER DEFAULT 1,        -- 下次出現的間隔天數
    next_review     DATE NOT NULL,
    reviews_total   INTEGER DEFAULT 0,
    reviews_correct INTEGER DEFAULT 0,
    last_reviewed   DATE,
    status          TEXT DEFAULT 'learning'   -- learning / review / mature
);

-- 每日課程紀錄
CREATE TABLE daily_lesson (
    date            DATE PRIMARY KEY,
    theme           TEXT,
    new_vocab_ids   TEXT,                     -- JSON array
    review_vocab_ids TEXT,                    -- JSON array
    completed       BOOLEAN DEFAULT 0,
    completed_at    TIMESTAMP,
    duration_secs   INTEGER                   -- 你花了多久
);

-- 練習活動（完形填空、翻譯等）
CREATE TABLE practice (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    lesson_date    DATE,
    activity_type  TEXT,                      -- cloze / translate / mcq
    content_json   TEXT,                      -- 題目 + 答案
    user_answer    TEXT,
    correct        BOOLEAN,
    answered_at    TIMESTAMP
);

-- 全局進度追蹤
CREATE TABLE progress (
    metric         TEXT PRIMARY KEY,
    value          TEXT,
    updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- metrics: total_learned, streak_days, current_theme_week, estimated_level
```

## 6. 程式架構

```
agents/english_learner/
├── Dockerfile                  # python:3.12-slim + FastAPI
├── requirements.txt            # fastapi, uvicorn, aiosqlite, httpx, jinja2, apscheduler, python-dotenv
├── main.py                     # FastAPI app + 排程
├── llm_client.py               # LLM 包裝（與 news_digest 共用設計）
├── srs.py                      # SM-2 演算法
├── lesson_generator.py         # 每日課程生成（呼叫 LLM）
├── db.py                       # SQLite 操作
├── routes/
│   ├── pages.py                # 渲染 HTML 頁面
│   └── api.py                  # /api/review, /api/answer 端點
├── templates/                  # Jinja2 模板
│   ├── base.html
│   ├── today.html              # 今日課程（Anki 卡片 UI）
│   ├── history.html            # 歷史
│   └── stats.html              # 學習統計
├── static/
│   ├── style.css               # 簡潔卡片風 CSS
│   └── app.js                  # 翻牌互動（極少 JS）
└── seed_data.py                # 初始種子詞彙（10 個基本詞）
```

> **與最初規格的差異**：實際實作沒有 `routes/` 子資料夾，所有端點直接放 `main.py`。新增 `usage_tracker.py` 與 `local_time.py`。templates 加了 `_card.html` 與 `history_detail.html`。

## 6a. 函式索引

### main.py（FastAPI app + 排程器）

| 端點 / 函式 | 簽名 | 作用 |
|---|---|---|
| `GET /` | → HTML | 渲染今日課程 today.html |
| `GET /history` | → HTML | 渲染歷史 history.html |
| `GET /history/{date_str}` | → HTML | 該日詳情 history_detail.html |
| `GET /healthz` | → JSON | 健康檢查 |
| `POST /api/answer` | form: vocab_id, correct | 更新 SRS、回 JSON |
| `POST /api/complete` | — | 標記今日完成、redirect / |
| `_scheduled_generate()` | `()` | 05:00 cron 觸發：產今日 lesson + 推 Telegram |
| `_start_scheduler()` | `()` | 建 BackgroundScheduler、註冊 daily_lesson job |

### db.py

| 函式 | 簽名 | 作用 |
|---|---|---|
| `init_db()` | `()` | 建表 + ALTER 加 definition_en 欄位（migration） |
| `get_known_words()` | `() -> list[str]` | 已存單字清單（給 LLM excluded） |
| `insert_vocab(items)` | `(list[dict]) -> list[int]` | 插入 vocab + 初始 SRS（next_review=today） |
| `get_vocab_by_ids(ids)` | `(list[int]) -> list[dict]` | 依 ID 撈詳情 |
| `get_due_review_ids(today, limit)` | `(str, int) -> list[int]` | 取到期複習卡 ID |
| `filter_unreviewed_on(vocab_ids, date)` | `(list[int], str) -> list[int]` | 過濾掉「該日已答」的卡 |
| `get_lesson(d)` | `(str) -> dict\|None` | 取某日 lesson 紀錄 |
| `upsert_lesson(d, theme, new_ids, review_ids)` | — | 寫入今日 lesson |
| `mark_lesson_complete(d)` | `(str) -> None` | 點「Mark today complete」時 |
| `get_recent_lessons(limit)` | `(int) -> list[dict]` | history 頁用 |
| `current_streak()` | `() -> int` | 連續完成天數 |
| `update_srs(vocab_id, ease, interval_days, next_review, correct)` | — | SM-2 更新 |
| `get_srs(vocab_id)` / `get_srs_state_for_ids(ids)` | — | 讀 SRS 狀態 |
| `get_progress()` | `() -> dict` | 整體統計（total/accuracy/days_done） |

### srs.py

| 函式 | 簽名 | 作用 |
|---|---|---|
| `next_schedule(ease, interval_days, correct)` | `(float, int, bool) -> (float, int, str)` | 簡化版 SM-2：算下次 ease、interval、next_review_iso |

### lesson_generator.py

| 函式 | 簽名 | 作用 |
|---|---|---|
| `generate_new_vocab(n, max_retries)` | `(int=5, int=2) -> list[int]` | LLM 產生新詞、寫 DB；含 1s/2s 退避重試 |
| `get_or_create_today_lesson()` | `() -> dict` | idempotent：今日 lesson 不存在則 LLM 生成 |
| `seed_if_empty()` | `()` | 空 DB 灌入 SEED_VOCAB |
| `backfill_english_definitions()` | `()` | 對舊資料補 `definition_en` |
| `_current_week_index()` | `() -> int` | 算現在是第幾週（決定主題） |
| `_start_date()` | `() -> date` | 從 env 或今日決定起算日 |
| `_parse_vocab_json(raw)` | `(str) -> list[dict]` | LLM 回傳 JSON 容錯解析 |

### local_time.py（時區工具）

| 函式 | 簽名 | 作用 |
|---|---|---|
| `now()` | `() -> datetime` | timezone-aware now（讀 TZ env） |
| `today()` | `() -> date` | timezone-aware date |
| `today_str()` | `() -> str` | ISO 日期字串 |

### prompts.py

| 常數 | 用途 |
|---|---|
| `VOCAB_GEN_SYSTEM` | LLM 角色 + JSON 輸出規則 |
| `VOCAB_GEN_USER_TEMPLATE` | 主題、級別、排除清單填入 |
| `THEMES` | 12 週主題清單 |

| 函式 | 簽名 | 作用 |
|---|---|---|
| `theme_for_week(week_index)` | `(int) -> (str, str, int)` | 回 (theme_key, theme_zh, target_level) |

### llm_client.py

| 函式 | 簽名 | 作用 |
|---|---|---|
| `LLMClient.chat(system, user, max_tokens, temperature)` | — | 呼 NVIDIA Build + 寫入 usage_tracker |

### telegram_sender.py

| 函式 | 簽名 | 作用 |
|---|---|---|
| `send(text)` | `(str) -> bool` | 推 Telegram（每日課程通知用） |

### usage_tracker.py
詳見 [usage-tracking.md](./usage-tracking.md)。

## 7. 完整容器架構

```yaml
services:
  news_digest:        # 已存在
    ...
  
  english_learner:    # 新增
    build: ./english_learner
    container_name: nemoclaw_english_learner
    env_file: .env
    restart: unless-stopped
    mem_limit: 200m
    volumes:
      - english_data:/data
      - english_static:/static
    expose: [8000]    # FastAPI port，不對外
    
  nginx:              # 新增（反向代理）
    image: nginx:alpine
    container_name: nemoclaw_nginx
    restart: unless-stopped
    mem_limit: 50m
    volumes:
      - ./nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - english_static:/usr/share/nginx/html/learn:ro
    ports: ["8080:80"]
    depends_on: [english_learner]

volumes:
  news_digest_data:
  english_data:
  english_static:
```

**Cloudflare Tunnel 端**（已存在 `/root/.cloudflared/`）：
- 新增 ingress 規則：`learn.<你的域名>.com → http://localhost:8080`
- 不需要對外開 80/443 port，安全

## 8. LLM 模型選擇

| 模型 | 月成本 | 教學品質 | 推薦度 |
|---|---|---|---|
| **Gemini 3 Flash** ⭐ | $0.04 | 高 | **首選** |
| Gemini 3 Pro | $0.51 | 最高 | 預算寬可選 |
| Claude 3.7 Sonnet | $1.50 | 最高 | 預算寬可選 |
| Llama 3.3 70B (NVIDIA Build) | $0 | 中 | 過渡用 |

**起手建議**：先用 NVIDIA Build 的 Llama 3.3 70B（免費、與 news_digest 共用 API key），跑兩週確認流程沒問題，再換到 Gemini 3 Flash 提升品質。

需要你準備：
- Gemini API key（之後升級時）：https://aistudio.google.com/apikey

## 9. 資源用量估算（1 GB Linode）

| 元件 | 預估 RAM |
|---|---|
| Linux + Docker daemon（既有） | ~400 MB |
| news_digest（既有） | 34 MB |
| english_learner（新） | ~150 MB |
| nginx（新） | ~20 MB |
| cloudflared tunnel（已運行？） | ~50 MB |
| **合計** | **~654 MB** |
| **剩餘可用** | **~310 MB** |

仍在 1 GB 機可承受範圍。**Agent 2（GitLab MR Reviewer，預估 ~100 MB）加入後會降到 ~210 MB 餘裕**，但仍可行。若再加 Agent 3（RAG），就要考慮升級到 Linode 2 GB（$12/月）。

## 10. 每日 Token 用量估算

| 用途 | 預估 tokens |
|---|---|
| 生成今日 5 個新詞（含定義 + 例句） | ~1500 |
| 生成 2 題完形填空 | ~500 |
| 生成 1 題翻譯 | ~300 |
| 生成 3 題選擇題 | ~700 |
| 每日合計 | **~3000** |
| 每月合計 | **~90K** |

**月成本**（Gemini 3 Flash）：< $0.05 USD

## 11. 開發階段切割

| Phase | 內容 | 估時 |
|---|---|---|
| **Phase 1 MVP** | 種子詞庫 + 每日生成 + 基本 HTML 卡片 + SQLite | 1 個下午 |
| **Phase 2 互動** | FastAPI 端點接點擊回饋 + SRS 更新 | 2–3 小時 |
| **Phase 3 統計** | 進度頁面 + Telegram 每日提醒 | 1–2 小時 |
| **Phase 4 升級** | 換 Gemini Flash + 圖片/發音 | 之後再說 |

**建議**：先做 Phase 1，跑通整條鏈再加互動性。**避免一次做太完整然後卡在某個小問題**。

## 12. 開工前需要你提供的資訊

1. **你的 Cloudflare 域名**：例如 `bolin.dev`、`mysite.com`？
2. **subdomain 偏好**：`learn`、`en`、`english`？最終會是 `learn.你的域名.com`
3. **Cloudflare Tunnel 是否還在運行**：去 https://one.dash.cloudflare.com → Zero Trust → Networks → Tunnels 確認 `ubuntu-bb-project`（或類似）是 **Active** 還是 **Inactive**
4. **時段偏好**：每日課程在幾點生成？（建議：清晨 05:00，這樣你早上看就有了）
5. **要不要 Telegram 整合**：每日課程生成後推一條「今日課程已就緒」的訊息到 Telegram？
6. **要不要 audit 進度**：每週日推一個「本週學了 X 個詞，正確率 Y%」總結到 Telegram？

## 13. 與 NemoClaw 概念的對應

| 本 Agent 元件 | NemoClaw 概念 |
|---|---|
| FastAPI app | OpenClaw `Agent` |
| `lesson_generator.py` | OpenClaw `Tool` |
| `srs.py` | Agent 內部狀態邏輯 |
| Cloudflare Tunnel | NemoClaw 網路控制層 |
| nginx | Communication Adapter |
| SQLite | NemoClaw state store |
| Llama → Gemini 升級路徑 | Inference Router（手動版） |
| 點擊回饋 → SRS 更新 | Agent feedback loop |

## 14. 風險與已知限制

| 風險 | 緩解 |
|---|---|
| 1 GB RAM 緊張 | 設 `mem_limit`，超過自動 restart |
| LLM 產的詞會重複 | 每次生成把已存詞 ID 傳入 prompt 排除 |
| SRS 數據早期不可靠 | 至少累積 30 天數據再相信統計 |
| 你某天不打開（streak 中斷） | streak 設「7 天緩衝期」不歸零 |
| Cloudflare 出問題網站打不開 | DB 本身在 Linode，數據安全；可改用 SSH 直連看 |
| LLM 模型升級 prompt 失效 | Prompt 模板版本化（保留歷史版本） |

---

## 等你決定

請回答第 12 節 6 個問題，我就開始寫 Phase 1 MVP。或者先回答 1–3 也行（最關鍵的環境項目），其他可以邊做邊問。
