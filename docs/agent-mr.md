# MR stack：`mr_reviewer`（弱）+ `mr_agent`（強）

> 本專案的「GitLab MR」相關功能由**兩個 agent 協作**：
> - **`mr_reviewer`**（弱 agent）：GitLab webhook 來就自動審 MR、留 markdown 留言、推 Telegram
> - **`mr_agent`**（強 agent）：對話式，使用者在 Telegram 講話，LLM 自選 7 個工具操作 MR
>
> 兩者一被動一主動、互補。共用 GitLab API token 與用量追蹤。

---

## 0. 兩個 agent 一覽

| | `mr_reviewer` | `mr_agent` |
|---|---|---|
| 形態 | FastAPI webhook 接收器 | 長輪詢對話 bot |
| 觸發 | GitLab `merge_request` webhook | 你在 Telegram 對 @<your-mr-bot> 講話 |
| LLM 角色 | 內容生成器 | 決策者（自選 7 個工具） |
| 對外介面 | `https://mr.example.com/webhook` | 無 web；只 Telegram 對話 |
| 通知 bot | <TestBot>（@<your-test-bot>） | 自己（@<your-mr-bot>） |
| 寫入動作 | 自動留 markdown 留言到 MR | LLM 看對話判斷 |
| DB | `/data/reviewer.db`（reviewed_mrs 去重） | `/data/agent.db`（conversation） |
| 容器 RAM | ~29 MB | ~24 MB |
| Agent 強度 | 30% | 75% |

```
                 GitLab webhook
                       │ HTTPS POST
                       ▼
mr.example.com ─► cloudflared ─► nginx ─► mr_reviewer:8000
                                                 │ LLM + GitLab API
                                                 ▼
                                             MR 留言

Telegram (@<your-mr-bot>) ◄──── mr_agent ◄── 你的訊息
                                       │ ReAct loop
                                       │ 7 個工具
                                       ▼
                                   GitLab API + 本地 usage DB
```

---

## 1. `mr_reviewer`（弱 agent）

### 1.1 用途
任何被監聽的 repo 開了 MR → 30 秒內自動初審：抓 diff → LLM 寫繁中審查 → 在 MR 留 markdown 留言 → Telegram 推「🤖 MR review posted」。

### 1.2 程式結構
```
agents/mr_reviewer/
├── Dockerfile             # python:3.12-slim + TZ
├── requirements.txt       # fastapi, uvicorn, httpx, python-dotenv
├── main.py                # FastAPI /webhook + /healthz + BackgroundTask
├── reviewer.py            # fetch diff → LLM 審 → post 留言
├── gitlab_client.py       # GitLab REST API
├── llm_client.py          # 帶 retry + usage 追蹤
├── prompts.py             # REVIEW_SYSTEM + USER_TEMPLATE
├── telegram_sender.py     # 推 <TestBot> bot
├── storage.py             # SQLite reviewed_mrs 去重
└── usage_tracker.py
```

### 1.3 函式索引

| 檔案 | 函式 / 端點 | 作用 |
|---|---|---|
| `main.py` | `GET /healthz` | 健康檢查 |
| | `POST /webhook` | 驗 X-Gitlab-Token → 過濾 → queue 背景審查 |
| | `_review_in_background(project, attrs)` | 跑 reviewer + 推 Telegram |
| | `_monitored_projects()` | 讀 env 監聽清單 |
| `reviewer.py` | `review_mr(project, attrs)` | 主流程：fetch → LLM → 留言 |
| | `_format_diff(changes)` | 串 diff + 截斷 |
| `gitlab_client.py` | `fetch_mr_diffs(project_id, mr_iid)` | GET /merge_requests/:iid/changes |
| | `post_mr_comment(project_id, mr_iid, body)` | POST /merge_requests/:iid/notes |
| `llm_client.py` | `LLMClient.chat(...)` | NVIDIA Build + 3 次重試 + usage |
| `storage.py` | `init_db / already_reviewed / mark_reviewed` | 按 commit SHA 去重 |
| `telegram_sender.py` | `send(text)` | 推 <TestBot>（通知用） |

### 1.4 Webhook 流程
```
GitLab POST /webhook (X-Gitlab-Token=<secret>)
   ↓ 驗 token, action ∈ (open, reopen, update), monitored project, not dup
background.add_task(_review_in_background)
   ↓ 立即回 200（GitLab webhook timeout 10s）
   ├─ fetch_mr_diffs() → diff
   ├─ _format_diff() → 串字串，超 30k 截斷
   ├─ llm.chat(REVIEW_SYSTEM, prompt) → markdown 審查
   ├─ post_mr_comment() → 真的留在 MR
   └─ storage.mark_reviewed()
推 Telegram「🤖 MR review posted」
```

### 1.5 LLM 呼叫
- model: `meta/llama-3.3-70b-instruct`
- temperature 0.3（穩定審查）
- max_tokens 1500
- 3 次重試（1s/2s 退避）

### 1.6 設定（`.env`）
| 變數 | 範例 |
|---|---|
| `GITLAB_TOKEN` | `glpat-...`（要 `api` scope） |
| `GITLAB_BASE_URL` | `https://gitlab.com` |
| `GITLAB_WEBHOOK_SECRET` | `<openssl rand -hex 32>` |
| `GITLAB_MONITORED_PROJECTS` | `owner/repo1,owner/repo2` |
| `MR_REVIEW_MAX_DIFF_CHARS` | 30000 |

---

## 2. `mr_agent`（強 agent）

### 2.1 用例
| 你說 | agent 做 |
|---|---|
| 「列出 open 的 MR」 | `list_open_mrs()` |
| 「看一下 MR 1 內容」 | `fetch_mr_details(1)` |
| 「MR 1 改了什麼」 | `fetch_mr_diff(1)` |
| 「MR 1 有人留言嗎」 | `fetch_mr_comments(1)` |
| 「在 MR 1 留 LGTM」 | **`post_mr_comment(1, "LGTM")`**（寫入） |
| 「看 task_goal.txt 內容」 | `get_file_content("task_goal.txt", "main")` |
| 「我這週用多少 token」 | `get_api_usage(7)` |
| 「MR 1 會不會有 bug?」 | `fetch_mr_details` + `fetch_mr_diff` 串接後判斷 |
| `/start` / `/help` | 顯示用法 |
| `/reset` | 清對話記憶 |

### 2.2 程式結構
```
agents/mr_agent/
├── Dockerfile
├── requirements.txt
├── main.py                # 長輪詢 + /help + setMyCommands
├── agent.py               # ReAct loop + 重複偵測
├── tools.py               # 7 個工具實作
├── tool_specs.py          # OpenAI function-call schema
├── llm_client.py
├── gitlab_client.py
├── prompts.py
├── telegram_bot.py
├── storage.py
└── usage_tracker.py
```

### 2.3 LLM 工具（7 個）

| 工具 | 簽名 | 用途 | 動作類型 |
|---|---|---|---|
| `list_open_mrs` | `()` | 列出 open MR | 讀 GitLab |
| `fetch_mr_details` | `(mr_iid: int)` | MR metadata | 讀 GitLab |
| `fetch_mr_diff` | `(mr_iid: int)` | diff 內容 | 讀 GitLab |
| `fetch_mr_comments` | `(mr_iid: int)` | 既有留言 | 讀 GitLab |
| `get_file_content` | `(file_path: str, ref: str = "main")` | 讀 repo 任一 file | 讀 GitLab |
| **`post_mr_comment`** | `(mr_iid: int, body: str)` | **在 MR 留言** | **寫 GitLab ⚠️** |
| `get_api_usage` | `(days: int = 7)` | LLM API 累計用量 | 讀 /usage/api_usage.db |

`post_mr_comment` 有 prompt 規則：「除非使用者明確要 LGTM / 留言 / approve，否則不要呼叫」。

### 2.4 內部函式索引

| 檔案 | 函式 | 作用 |
|---|---|---|
| `agent.py` | `run(chat_history) -> dict` | ReAct loop |
| | `_call_sig(tool_calls)` | 重複偵測簽名 |
| `tools.py` | `execute(name, args) -> dict` | 工具分派 |
| `main.py` | `handle_message(message)` | 訊息派發 |
| `gitlab_client.py` | `list_open_mrs / get_mr / get_mr_changes / get_mr_notes / post_mr_note / get_file_content` | API 操作 |
| `telegram_bot.py` | `send_message / send_chat_action / set_my_commands / get_updates` | Telegram I/O |
| `storage.py` | `save_message / get_recent_history / clear_history / get_offset / set_offset` | 對話 + offset |

### 2.5 ReAct loop + 防呆
```
for i in range(MAX_ITERATIONS=8):
    resp = LLM.chat(messages, tools=TOOL_SPECS)
    if resp.tool_calls:
        if sig == last_sig:                    # 偵測重複工具呼叫
            return LLM.chat(messages, tools=None)  # 強制文字回答
        last_sig = sig
        for tc in resp.tool_calls:
            messages.append(execute_tool(tc))
    else:
        return resp.content
```

加上 `int(...)` 強制轉型避免 Llama 把整數傳成字串。

### 2.6 Bot 介面增強

啟動時呼叫 `setMyCommands`：
- `/help` — 顯示用法 + 範例
- `/reset` — 清除對話記憶

owner-only：訊息 chat_id ≠ `AGENT_OWNER_CHAT_ID` 直接丟掉。

### 2.7 設定（`.env`）
| 變數 | 範例 |
|---|---|
| `AGENT_TELEGRAM_BOT_TOKEN` | <bot-token> |
| `AGENT_OWNER_CHAT_ID` | 8000998945 |
| `AGENT_MAX_ITERATIONS` | 8 |
| `AGENT_TOOL_RESULT_MAX_CHARS` | 6000 |
| `AGENT_DIFF_TRUNCATE_CHARS` | 8000 |

加上 `GITLAB_*`、`LLM_*`、`USAGE_*` 共用。

---

## 3. 對話流範例（強 agent 的精髓）

```
你: MR 1 改了什麼東西，會不會有 bug?

agent 想：「兩個問題串著。先抓 metadata、再看 diff。」
agent → tool_call: fetch_mr_details(1)
                   → 標題「Edit task_goal.txt」、作者 bolin1314
agent → tool_call: fetch_mr_diff(1)
                   → task_goal.txt 加一行 comment、無邏輯
agent → final reply: "MR !1 只在 task_goal.txt 加一行 comment，
                      無邏輯改動、無風險。
                      (3 steps, 2 tool calls)"
```

**3 個 LLM 呼叫 + 2 個工具呼叫 = 一次 agent loop**。

對比 mr_reviewer：webhook 來 → 固定 pipeline 走完，LLM 不做選擇。

---

## 4. 為什麼 mr_agent 是「強 agent」

| 維度 | mr_reviewer | mr_agent |
|---|---|---|
| 目標感知 | 寫死「收 MR 就審」 | 看對話判斷當下目標 |
| 規劃 | 無 | LLM 決定步驟順序 |
| 工具選擇 | 無 | LLM 從 7 個工具自選 |
| 多步推理 | 無 | tool → 觀察 → tool → 觀察 |
| 對話記憶 | 無 | 有 |
| 自我修正 | 無 | tool 出錯時 LLM 可換方法 |
| **agent score** | 30% | 75% |

剩 25% 是 NemoClaw 才有的：self-reflection、pre-planning、multi-agent、audit、sandbox。

---

## 5. 故障容忍

| 失敗 | 行為 |
|---|---|
| GitLab webhook 簽章錯 | 401 不審 |
| LLM timeout | 3 次重試（1s/2s 退避） |
| diff 太大 | 截斷前 30k 字元、留言註明 |
| 同一 commit 重複觸發 | storage 按 SHA 去重 |
| Llama 重複呼叫工具 | agent.py 偵測 → 強制文字回答 |
| Llama 傳字串給 int 參數 | `int(...)` 強制轉型 |
| 容器 OOM | docker restart 自動拉起 |
| 對話歷史過長 | `max_messages=30` 限制 |

---

## 6. 速查表

**手動審某個 MR**（繞過 webhook）：
```bash
docker exec nemoclaw_mr_reviewer python -c "
from reviewer import review_mr
print(review_mr(
  {'id': PROJECT_ID, 'path_with_namespace': 'bolin1314/nemoclaw-practice'},
  {'iid': 1, 'title': '...', 'last_commit': {'id': 'SHA'}, ...}
))"
```

**強制重審**（清 dedup 後手動觸發）：
```bash
docker exec nemoclaw_mr_reviewer python -c "
import sqlite3
c = sqlite3.connect('/data/reviewer.db')
c.execute('DELETE FROM reviewed_mrs WHERE mr_iid=1')
c.commit()
"
# 再去 GitLab webhook 列表 Test
```

**看 mr_agent log**：
```bash
docker logs nemoclaw_mr_agent -f
```

**重啟 stack 的 MR 部分**：
```bash
cd /root/nemoclaw-practice/agents
docker compose restart mr_reviewer mr_agent
```

**清對話**（在 Telegram）：`/reset`
