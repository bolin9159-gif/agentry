# 專案架構總覽：5 個 AI Agent 的設計與實作

> **目的**：解釋本專案 5 個已部署 agent 的整體架構、弱 / 強 agent 的區分、共用的基礎元件，以及給未來自己看時最快定位的入口。
>
> **適讀對象**：未來的自己（幾個月後回看時）、看本 repo 的人。
>
> **目前部署**：5 個 agent + nginx + cloudflared = 7 個容器，跑在 1 GB Linode Nanode。
>
> **狀態**：
> - 弱 agent（cron / webhook 驅動的固定 pipeline）：`news_digest`、`english_learner`、`mr_reviewer`
> - 強 agent（Telegram 對話 + LLM tool-use）：`mr_agent`、`news_agent`

---

## 1. 高層架構

```
┌──────────────────────────────────────────────────────────────────┐
│  Linode Nanode 1 GB  (Ubuntu 24.04, ip=<linode-ip>)          │
│                                                                  │
│  Docker Compose (project "agents")                               │
│  ┌─────────────────────┐  ┌──────────────────────┐               │
│  │ nemoclaw_           │  │ nemoclaw_            │               │
│  │ news_digest         │  │ english_learner      │               │
│  │ (背景 worker)        │  │ (FastAPI + 背景排程)  │               │
│  │                     │  │                      │               │
│  │ BlockingScheduler   │  │ BackgroundScheduler  │               │
│  │ cron 0 8 * * *      │  │ cron 0 5 * * *       │               │
│  │   └─► run_digest()  │  │   └─► _scheduled_    │               │
│  │                     │  │       generate()     │               │
│  │ SQLite              │  │ SQLite               │               │
│  │ digest.db (volume)  │  │ learner.db (volume)  │               │
│  └─────────────────────┘  └────────┬─────────────┘               │
│                                    │ :8000 (HTTP)                │
│                                    ▼                             │
│  ┌─────────────────────┐  ┌──────────────────────┐               │
│  │ nemoclaw_nginx      │◄─┤ reverse proxy        │               │
│  │ (反向代理)            │  │                      │               │
│  └────────┬────────────┘  └──────────────────────┘               │
│           │ :80                                                  │
│           ▼                                                      │
│  ┌─────────────────────┐                                         │
│  │ nemoclaw_           │                                         │
│  │ cloudflared         │   tunnel: nemoclaw-stack                │
│  │ (QUIC tunnel)       │                                         │
│  └─────────────────────┘                                         │
└─────────────┬────────────────────────────────────────────────────┘
              │ outbound QUIC (no inbound port open)
              ▼
   ┌───────────────────────────────────────┐
   │  Cloudflare CDN edge (JP / SG)        │
   │                                       │
   │   learn.example.com  ←─ users        │
   └───────────────────────────────────────┘

  外部依賴：
    - NVIDIA Build API     (推理) https://integrate.api.nvidia.com/v1
    - Telegram Bot API     (通知) https://api.telegram.org
    - RSS / arXiv          (新聞素材)
```

**設計原則**：
- 不對外開放任何主機 port（連 SSH 之外都不開）
- 所有 web 流量走 Cloudflare Tunnel（outbound only，origin IP 不曝光）
- LLM 推理外包（無 GPU 主機跑不動本地模型）
- 持久狀態用 SQLite（無另開 DB 服務）

---

## 2. Agent 1：news_digest

### 2.1 用途
每天 **08:00 Asia/Taipei** 從 RSS / arXiv 抓新聞與論文，LLM 摘要為繁中 1–2 句，推 Telegram。

| 解決什麼 | 怎麼解 |
|---|---|
| 不想點 N 個網站 | 集中抓取 + 集中摘要 |
| 英文新聞看太慢 | LLM 中文化 |
| 標題殺、廣告氾濫 | 系統 prompt 要 LLM 回 `SKIP` 過濾 |
| 看過的重複看 | DB 用 SHA1(item_id) 去重 + 跨來源 Jaccard 標題去重 |

### 2.2 程式結構
```
agents/news_digest/
├── Dockerfile              # python:3.12-slim + 4 pip 套件
├── requirements.txt        # httpx, feedparser, apscheduler, python-dotenv
├── main.py                 # 入口 + BlockingScheduler
├── sources.py              # fetch_rss(), fetch_arxiv()
├── llm_client.py           # NVIDIA Build OpenAI 相容介面
├── prompts.py              # SUMMARIZE_SYSTEM + USER_TEMPLATE
├── telegram_sender.py      # POST /sendMessage + 4096 字元切分
└── storage.py              # SQLite (sent_items 表)
```

### 2.3 LLM 呼叫方式

走 **NVIDIA Build**（[https://integrate.api.nvidia.com/v1](https://integrate.api.nvidia.com/v1)，OpenAI 相容介面），模型 `meta/llama-3.3-70b-instruct`。

```python
# llm_client.py 核心
r = httpx.post(
    f"{LLM_BASE_URL}/chat/completions",
    headers={"Authorization": f"Bearer {LLM_API_KEY}"},
    json={
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SUMMARIZE_SYSTEM},   # 固定角色定義
            {"role": "user",   "content": user_msg},           # 變動：標題+內文
        ],
        "max_tokens": 150,
        "temperature": 0.3,   # 低溫：摘要要穩定
    },
    timeout=30,
)
```

每篇文章呼叫一次 LLM（不批次）— 失敗局部化、未來可改成 async 並行。

### 2.4 排程觸發鏈

```python
# main.py
scheduler = BlockingScheduler(timezone="Asia/Taipei")
scheduler.add_job(
    run_digest,
    CronTrigger.from_crontab("0 8 * * *", timezone="Asia/Taipei"),
    id="daily_digest",
    max_instances=1,   # 上次未跑完不重疊
    coalesce=True,     # 主機 stop 再 up 不補跑、只跑最近一次
)
scheduler.start()   # 阻塞主執行緒 — 容器主程式就是排程器
```

`run_digest()` 流程：
```
1. fetch_category(TECH_RSS_FEEDS,  "tech",  5)   # HN + Verge
2. fetch_category(WORLD_RSS_FEEDS, "world", 5)   # BBC + Guardian
   ↓ 池子 ~20 items
3. dedup_by_title(threshold=0.6)                  # Jaccard 標題去重
4. select_diverse_top(items, 3) × 2 類別          # 跨來源 round-robin
   ↓ 6 items
5. filter: storage.is_sent(item_id) == False      # DB 去重已推
   ↓ N new items
6. for each item:
     llm.chat(system, user)                       # 每篇一次 LLM
     若 LLM 回 SKIP → 標記為 sent（不推但不再拉）
7. TelegramSender().send(formatted_digest)
8. storage.mark_sent(...)                         # 寫 DB
```

### 2.5 對外介面
**無 HTTP 端點**。容器只主動推 Telegram，使用者不存取任何 URL。

詳細說明見 [agent-1-news-digest.md](./agent-1-news-digest.md)。

---

## 3. Agent E：english_learner

### 3.1 用途
**每天 05:00 Asia/Taipei 自動產生 5 個新單字** + 翻牌學習介面，內建 SRS 間隔重複，掛在 `learn.example.com`。

| 解決什麼 | 怎麼解 |
|---|---|
| 每天該學什麼 | 主題 12 週循環，LLM 按主題生成 |
| 沉浸式學習 | 全英文 UI |
| 卡住要救援 | 每張卡可選擇展開繁中翻譯 |
| 不記得學過什麼 | SRS（簡化版 SM-2）安排到期日 |
| 不知該複習什麼 | get_due_review_ids(today) 自動排 |
| 隨身 | Web app + Cloudflare CDN，任何裝置瀏覽器 |

### 3.2 程式結構
```
agents/english_learner/
├── Dockerfile               # python:3.12-slim + FastAPI 等
├── requirements.txt
├── main.py                  # FastAPI app + BackgroundScheduler
├── db.py                    # SQLite schema + 操作 + 自動 migration
├── srs.py                   # 簡化版 SM-2 演算法
├── lesson_generator.py      # LLM 觸發 + lesson 組裝 + 種子 + backfill
├── llm_client.py            # 與 news_digest 同設計
├── prompts.py               # VOCAB_GEN_SYSTEM + THEMES 12 週清單
├── telegram_sender.py       # 課程通知
├── seed_data.py             # 10 個基礎商務詞（離線種子）
├── templates/               # Jinja2
│   ├── base.html
│   ├── today.html
│   ├── _card.html           # 單張卡片元件
│   └── history.html
└── static/
    ├── style.css            # 純 CSS 卡片翻牌、漸層、confetti
    └── app.js               # TTS + 鍵盤 + AJAX + 翻譯切換
```

### 3.3 資料模型（SQLite）

```sql
-- 詞彙卡
vocab(id, word UNIQUE, phonetic, pos,
      definition_en, definition_zh,
      example_en, example_zh,
      theme, difficulty, created_at)

-- 間隔重複狀態（每張卡一筆）
srs(vocab_id, ease, interval_days,
    next_review, reviews_total, reviews_correct,
    last_reviewed, status)

-- 每日課程
daily_lesson(date PRIMARY, theme,
             new_vocab_ids JSON, review_vocab_ids JSON,
             completed, completed_at)

-- 全域進度指標
progress(metric PRIMARY, value, updated_at)
```

`init_db()` 含自動 migration：
```python
cols = [r["name"] for r in c.execute("PRAGMA table_info(vocab)").fetchall()]
if "definition_en" not in cols:
    c.execute("ALTER TABLE vocab ADD COLUMN definition_en TEXT")
```

### 3.4 LLM 呼叫方式

同樣走 NVIDIA Build，但任務更複雜 — 要回**結構化 JSON**：

```python
SYSTEM = """你是 TOEIC 英語教學專家。
產出純 JSON 陣列，不要 markdown code fence、不要任何解釋文字。
每個物件必須有：word, phonetic, pos, definition_en, definition_zh,
example_en, example_zh, difficulty
排除使用者已學過的單字（會在 user message 中給）"""

USER = f"主題：{theme} | 目標 TOEIC {level} | 要 5 個新詞 | 已學: {known_list}"

raw = llm.chat(SYSTEM, USER, max_tokens=1800, temperature=0.7)  # 高溫: 多樣詞彙
items = _parse_vocab_json(raw)         # 容錯解析
db.insert_vocab(items)
```

容錯解析模式（Llama 偶爾會包 markdown code fence）：
```python
def _parse_vocab_json(raw: str) -> list[dict]:
    cleaned = re.sub(r"^```(?:json)?\s*|```$", "", raw.strip(), flags=re.DOTALL)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", cleaned, re.DOTALL)  # 撈第一個陣列
        return json.loads(m.group(0))
```

### 3.5 排程觸發鏈

**用 BackgroundScheduler 而非 Blocking** — FastAPI 才是主執行緒：

```python
sched = BackgroundScheduler(timezone="Asia/Taipei")
sched.add_job(_scheduled_generate,
              CronTrigger.from_crontab("0 5 * * *", timezone="Asia/Taipei"),
              id="daily_lesson", max_instances=1, coalesce=True)
sched.start()   # 不阻塞，FastAPI 繼續跑

def _scheduled_generate():
    lesson = lesson_generator.get_or_create_today_lesson()  # 內部呼 LLM
    telegram_sender.send(f"🎓 今日課程已就緒... https://learn.example.com/")
```

`get_or_create_today_lesson()` 是 **idempotent** — 排程觸發 OR 使用者首次訪問都會建立今日 lesson，多次呼叫不會重複建。

### 3.6 URL → 程式映射

| URL | 方法 | 處理函式 | 作用 |
|---|---|---|---|
| `/` | GET | `home()` | 渲染 today.html，懶生成今日 lesson |
| `/history` | GET | `history()` | 列出近 30 天 + streak 連續天數 |
| `/api/answer` | POST | `api_answer()` | 接受「會 / 不會」，更新 SRS |
| `/api/complete` | POST | `api_complete()` | 標記今日完成 |
| `/healthz` | GET | nginx 直回 200 | 健康檢查（不打 upstream） |
| `/static/*` | GET | FastAPI StaticFiles | CSS / JS |

完整請求路徑：
```
Browser (https://learn.example.com/)
    ↓ HTTPS + QUIC
Cloudflare CDN  (cache for /static/*; pass for /, /api/*)
    ↓ QUIC tunnel
cloudflared 容器
    ↓ HTTP /etc/cloudflared/config.yml ingress 規則
nginx 容器 :80   (location /static/ → Cache-Control: max-age=60)
                 (location /        → reverse proxy)
    ↓ http://english_learner:8000
FastAPI (uvicorn)
    ↓
home() / api_answer() / ...
    ↓
db.* + lesson_generator.* + LLM if needed
    ↓
Jinja2 template render / JSON response
```

使用者按 `Got it` 按鈕的路徑（AJAX，不重整頁面）：
```
button click
    ↓ JS event handler
fetch('/api/answer', {method:'POST', body: FormData{vocab_id, correct}})
    ↓
api_answer()
    ├─ db.get_srs(vocab_id)
    ├─ srs.next_schedule(ease, interval, correct=true)
    └─ db.update_srs(...)
    ↓
JSON {"ok": true, "next_in_days": 3}
    ↓ JS 收到
卡片淡出 (CSS class transition)
下張卡片 highlight (active border)
progress bar 推進
若 answered == total: spawnConfetti() + finish-banner
```

詳細說明見 [agent-english-learner.md](./agent-english-learner.md)。

---

## 4. 兩個 Agent 的對比

| 維度 | news_digest | english_learner |
|---|---|---|
| **形態** | 純背景 worker | 背景 worker + Web app |
| **觸發** | cron 主動推 | cron 自動 + 使用者瀏覽 lazy |
| **排程器** | BlockingScheduler | BackgroundScheduler |
| **使用者操作** | 0（純被動接收 Telegram） | 互動（翻牌、回饋、翻譯切換、鍵盤） |
| **輸出** | Telegram 訊息 | Web UI + Telegram 通知 |
| **LLM 用量** | 每篇 ~500 tokens × 6 = 3K/天 | 每日 ~2K tokens 生成 |
| **LLM 溫度** | 0.3（穩定摘要） | 0.7（多樣詞彙） |
| **LLM 輸出格式** | 純文字 | JSON 陣列 |
| **DB schema** | 1 張表（sent_items） | 4 張表（vocab / srs / lesson / progress） |
| **狀態複雜度** | 低（純去重） | 高（學習進度 + SRS 排程） |
| **資源用量** | ~11 MB RAM | ~45 MB RAM |
| **暴露端口** | 無 | 內部 8000 →（nginx 反向代理）→ tunnel |

---

## 5. AI 應用的關鍵設計重點

### 5.1 LLM 是「工具」，不是「引擎」
兩個 agent 都不靠 LLM 維持狀態 — LLM 只在**需要產生內容**那一刻被呼叫，狀態（已推、SRS、lesson、progress）全在 SQLite。**LLM 失憶不影響系統運作**。

這個區分很重要：許多人想用 LLM 做 agent 都會掉進「把所有狀態塞進對話 history」的陷阱，結果 context 越長越貴越慢越錯。

### 5.2 Prompt 模式：System 固定、User 變動

```
system: "你是 XX 員。規則 1、2、3... 輸出格式 ZZZ。"
user:   "資料：${title}\n${content}\n輸出："
```

- system 描述「**永遠不變的角色 + 規則 + 輸出格式**」
- user 提供「**這一次的輸入 + 輸出觸發**」（如「輸出：」結尾誘導模型）

token 最少、行為最穩定。

### 5.3 結構化輸出 + 容錯解析

LLM 偶爾會：
- 包 ```` ```json ```` ```` ``` ````
- 加開場白 "Here is the JSON:"
- 多空行 / 截斷

解析永遠加 fallback：
```python
try:
    return json.loads(stripped)
except json.JSONDecodeError:
    m = re.search(r"\[.*\]|\{.*\}", text, re.DOTALL)
    return json.loads(m.group(0))
```

### 5.4 溫度按任務選

| 任務 | Temperature | 為什麼 |
|---|---|---|
| 摘要 / 翻譯 / 分類 | 0.0–0.3 | 一致、可預測 |
| 創意 / 教學素材 | 0.6–0.9 | 多樣性 |
| 對話 / 角色扮演 | 0.7–1.0 | 自然 |
| 程式碼 | 0.0–0.2 | 正確 |

### 5.5 把上下文當「工具參數」傳，不要當「對話歷史」累積

```python
# ❌ 累積對話 history
messages = [system, prev1, prev2, ..., new_user]   # 越來越貴

# ✅ 每次只傳「這次需要的」
user = f"已學: {', '.join(known[-80:])}\n主題: {theme}\n要 5 個詞"
```

每次呼叫獨立、無狀態 — 與 agent 自身狀態管理解耦。

### 5.6 失敗降級（graceful degradation）

| 失敗點 | 降級行為 |
|---|---|
| RSS 來源 404 | 跳過該來源，其他繼續 |
| LLM API timeout | 該則標記「摘要失敗」、不阻塞其他 |
| LLM 回非 JSON | 整批跳過、log 警告、下次再試 |
| Telegram 失敗 | log 但 DB 狀態仍更新（避免重試風暴推爆 Telegram） |
| 容器 OOM | Docker `restart: unless-stopped` 自動拉起 |
| DB 空 / 損壞 | seed_data 當墊底（learner.db） |

### 5.7 排程哲學：軟承諾、容錯第一

```python
CronTrigger.from_crontab("0 8 * * *", timezone="Asia/Taipei")
    max_instances=1   # 防上次未跑完又觸發
    coalesce=True     # 主機停機恢復不補跑
```

定時排程**不能假設「準時跑」**：主機重啟、容器 OOM、網路抖動都會打亂。容錯設計（idempotent、去重、降級）比準時更重要。

### 5.8 MVP 優先、迭代加功能

兩個 agent 都是 **「能跑」→「能用」→「好用」** 三階段：
- news_digest：抓+推（MVP）→ 分類+去重 → 來源多樣性
- english_learner：種子+生成+顯示（MVP）→ TTS+鍵盤+SRS → 全英化+翻譯切換+history

每階段 commit 一次，**失敗 rollback 成本低**。

---

## 6. 共用基礎元件（為什麼後續 Agent 2/3 會快）

兩個 agent 共享的可重用元件：

| 元件 | 重用方式 |
|---|---|
| **LLM 客戶端**（30 行 `llm_client.py`） | 換 `LLM_MODEL` env var 即可換模型/廠商 |
| **APScheduler 模式** | 改 cron 字串即可改頻率 |
| **TelegramSender** | 換 emoji 開頭即可分類訊息（📰 / 🎓 / 🤖 ...） |
| **SQLite 持久化** | 每個 agent 一個 volume + DB 檔，互不干擾 |
| **Docker compose** | 加新 service block 即可加新 agent |
| **Cloudflare Tunnel** | `/root/.cloudflared/config.yml` 加一條 ingress 規則即可加新 subdomain |
| **Git workflow** | 改碼 → push → Linode pull → rebuild → up |
| **`?v=N` cache busting** | 改前端時 bump 版本號避免 CF cache |

### 強 agent 在新元件之上又多了什麼

`mr_agent` / `news_agent` 兩個強 agent 在前述基礎上新增：

- **OpenAI function-call schema 工具描述**（`tool_specs.py`）
- **ReAct loop**（`agent.run()`：LLM → tool → 結果 → LLM → ...）
- **重複工具呼叫偵測**（防 Llama 鬼打牆）
- **參數強制型別轉換**（Llama 偶爾傳 string `"30"` 給 int 參數）
- **Telegram 長輪詢**（不用對外開 port）
- **Owner-only chat 過濾**（安全）
- **setMyCommands**（Telegram UI 顯示 `/help` `/reset` 選單）
- **conversation memory**（SQLite 跨重啟記憶）

下一個 agent（不論做什麼領域）只要：
1. 寫該領域的工具實作（操作 X 系統的 N 個函式）
2. 寫 `tool_specs.py`（OpenAI 格式）
3. 寫 `prompts.py`（系統 prompt + 行為規則）
4. 其他 90% 可以從 mr_agent 複製改名

---

## 7. 「已做」與「沒做」清單

### 已做（從這個 repo 走過的里程碑）

- [x] Linode 雲端 + Docker + Cloudflare Tunnel + GitLab 倉庫 + git workflow
- [x] 5 個 agent（3 弱 + 2 強）皆部署運行
- [x] Web UI（learn.example.com）含 SRS、翻牌卡、發音、翻譯切換、history
- [x] LLM tool-calling（OpenAI function-call 格式，NVIDIA Build 相容）
- [x] 強 agent 重複工具呼叫偵測（治標但有效）
- [x] 跨 agent LLM API 用量追蹤 + 每日 07:05 報告
- [x] Telegram 三個 bot 分流（通知 / MR 對話 / News 對話）
- [x] 各 agent 容器 RAM <= 200 MB、總 stack 在 1 GB Linode 跑得舒服

### 沒做（刻意延後，不是漏）

| 沒做的事 | 為什麼延後 | 何時做 |
|---|---|---|
| OpenClaw / NemoClaw 框架 | 1 GB 主機跑不動 | 升級主機 + 概念熟之後 |
| 本地推理（Nemotron） | 沒 GPU | 開 GPU 機按需開關 |
| Privacy Router 真實實作 | 練習階段沒機敏資料 | 處理機敏資料時 |
| OpenShell sandbox | Docker 容器隔離已足夠 | 處理不信任程式碼時 |
| 多 agent 互相呼叫 | 目前每個 agent 各做各的 | 有需求時加 message bus 或 meta agent |
| Self-reflection（agent 自己審視結果） | LLM tool loop 已堪用 | 升級到 Gemini 後再加 |
| 結構化 audit log | 個人練習無 compliance 需求 | 接企業案前 |
| SSH key + 停用密碼登入 | 知道要做、未做 | 安全收尾時 |
| 換到 Gemini 3 Flash | Llama 還夠用 | tool-calling 品質撞牆時 |
| Notes RAG agent | 原計畫但暫不需要 | 有筆記要餵時 |

詳細的「真實 NemoClaw vs 練習版」對比見 [nemoclaw-cloud-setup.md](./nemoclaw-cloud-setup.md)。

---

## 8. 文件索引

| 文件 | 內容 |
|---|---|
| [task_goal.txt](../task_goal.txt) | 原始任務目標 |
| **[architecture-overview.md](./architecture-overview.md)** | **本文：總覽、設計、AI 應用重點** |
| [nemoclaw-cloud-setup.md](./nemoclaw-cloud-setup.md) | Linode 雲端建置步驟 + NemoClaw 角色對照 |
| [agent-news.md](./agent-news.md) | News stack：`news_digest`（弱）+ `news_agent`（強）|
| [agent-mr.md](./agent-mr.md) | MR stack：`mr_reviewer`（弱）+ `mr_agent`（強）|
| [agent-english-learner.md](./agent-english-learner.md) | 每日英文：FastAPI + SRS + 翻牌卡片 |
| [usage-tracking.md](./usage-tracking.md) | 跨 agent LLM API 用量追蹤 + 每日 07:05 報告 |

**目前部署的容器（7 個）**：

| 容器 | 角色 | 對話/通知介面 |
|---|---|---|
| `nemoclaw_news_digest` | 每日 07:00 新聞 + 07:05 用量報告（cron） | Telegram @<your-news-bot>（push）|
| `nemoclaw_english_learner` | 每日 05:00 英文 + Web UI | learn.example.com + Telegram @<your-test-bot>（push）|
| `nemoclaw_mr_reviewer` | GitLab MR webhook 自動審查 | Telegram @<your-test-bot>（push）|
| `nemoclaw_mr_agent` | 對話式 GitLab agent（強） | Telegram @<your-mr-bot>（雙向） |
| `nemoclaw_news_agent` | 對話式新聞 / 用量 agent（強） | Telegram @<your-news-bot>（雙向） |
| `nemoclaw_nginx` | Reverse proxy（learn / mr 子網域）| — |
| `nemoclaw_cloudflared` | Cloudflare Tunnel | — |

**Telegram bot 對照**：

| Bot | 用途 |
|---|---|
| **@<your-test-bot>**（<TestBot>） | english_learner 通知、mr_reviewer 自動審查通知 |
| **@<your-mr-bot>**（<MrAgentBot>） | mr_agent 對話 |
| **@<your-news-bot>**（<NewsAgentBot>） | news_digest 每日推播 + 用量日報 + news_agent 對話 |

---

## 9. 給未來自己的速查表

**「我要呼叫一次 LLM 怎麼寫？」**
看 `agents/*/llm_client.py` — 30 行，OpenAI 相容、可換廠商。

**「我要排個每日 N 點跑某函式？」**
看 `agents/*/main.py` 的 `_start_scheduler()` 或 main bottom。

**「我要新 agent 怎麼接到 Cloudflare 域名？」**
1. 寫 FastAPI / 任何 HTTP server，container 暴露內部 port
2. `nginx/default.conf` 加新 `server { server_name xxx.example.com; ... }`
3. `/root/.cloudflared/config.yml` 加 ingress 規則
4. Cloudflare 後台或 `cloudflared tunnel route dns nemoclaw-stack xxx.example.com`
5. `docker compose up -d`

**「我要 LLM 回 JSON 怎麼確保不爛？」**
1. System prompt 明寫「純 JSON 陣列，不要 code fence、不要解釋」
2. user prompt 結尾誘導「請直接回覆 JSON 陣列。」
3. 解析時用 try/except + regex 搜 `\[.*\]` fallback

**「Cloudflare 把舊 JS/CSS cache 卡住？」**
`base.html` 把 `<script src="/static/app.js?v=N">` 的 N bump 一下，commit。
（nginx 也設了 `Cache-Control: max-age=60` 但 CF 預設覆寫成 4h，bump version 最可靠）

**「Linode 端要怎麼拉新版？」**
```bash
cd /root/nemoclaw-practice
git pull https://oauth2:<TOKEN>@gitlab.com/bolin1314/nemoclaw-practice.git main
cd agents
docker compose build <service>
docker compose up -d <service>
```
