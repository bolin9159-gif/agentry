# 雲端主機建置 NemoClaw 練習環境：步驟與角色

本文件記錄 **本專案** 在 Linode 雲端主機上建置「**NemoClaw 練習環境**」的完整步驟與架構。
重點是：**我們建的不是真的 NemoClaw**，而是一套**模仿 NemoClaw 設計理念**、能跑在 1 GB Nanode 上的精簡版。

---

## 一、為什麼是「練習環境」而不是真的 NemoClaw

| 項目 | 真實 NemoClaw | 本練習環境 | 為什麼降規 |
|---|---|---|---|
| 主機規格 | 建議 ≥ 8 GB RAM、推理另需 GPU | Linode Nanode 1 GB（$5/月） | 練習階段不需要燒錢 |
| Agent 容器 runtime | NVIDIA OpenShell（k3s + sandbox） | 一般 Docker | OpenShell 在 1 GB 機跑不動 |
| Agent 框架 | OpenClaw（NVIDIA AI Agent 框架） | 自寫 Python script | 學習 agent 概念，不被框架綁住 |
| 推理後端 | 本地 Nemotron 模型 + GPU | NVIDIA Build API（雲端推理） | 沒 GPU，借免費額度 |
| Privacy Router | 內建模組，按規則路由本地/雲端 | 之後 Agent 3 自己實作 | 練到那一步再說 |
| 安全沙箱 | OpenShell 提供 namespace + 政策化網路 | Docker 容器隔離 | 學「沙箱化 agent」概念 |

**結論**：這是一個**用 Docker + Python + 雲端 API 模擬 NemoClaw 設計理念**的學習平台，等概念都通了再升級成真的 NemoClaw（建議升到 Shared 8 GB 主機後再做）。

---

## 二、整體架構

```
┌──────────────────────────────────────────────────────────────┐
│  使用者本機 (Windows, ~/agentry/)            │
│                                                              │
│  - 撰寫 agent 程式碼 (agents/news_digest/...)                │
│  - 保管機敏資訊 (secrets/linode.local.md, gitignored)         │
│  - 透過 SCP / 之後改 git 同步到雲端                            │
└────────────────────────────┬─────────────────────────────────┘
                             │ SCP / SSH (port 22)
                             ▼
┌──────────────────────────────────────────────────────────────┐
│  Linode Nanode 1 GB (Ubuntu 24.04, ip=<linode-ip>)       │
│                                                              │
│  /root/agents/                                               │
│    ├── docker-compose.yml      ← 編排所有 agent              │
│    ├── .env                    ← 共用機敏設定                │
│    └── news_digest/            ← Agent 1                     │
│                                                              │
│  ┌────────────────────────────────────────────┐              │
│  │  Docker daemon                              │              │
│  │  ┌───────────────────────────────────────┐ │              │
│  │  │  容器: nemoclaw_news_digest           │ │              │
│  │  │    - python:3.12-slim + 4 個套件      │ │              │
│  │  │    - mem_limit: 150 MB                │ │              │
│  │  │    - 持久化 volume → SQLite           │ │              │
│  │  └───────────────────────────────────────┘ │              │
│  └────────────────────────────────────────────┘              │
└─────────────┬────────────────────────────────┬───────────────┘
              │                                │
              │ HTTPS                          │ HTTPS
              ▼                                ▼
   ┌──────────────────────┐         ┌──────────────────────┐
   │ NVIDIA Build API     │         │ Telegram Bot API     │
   │ (Llama-3.3 推理)     │         │ (訊息推播)            │
   └──────────────────────┘         └──────────────────────┘
```

---

## 三、各元件擔任的角色（NemoClaw 對照表）

| 本練習元件 | NemoClaw 中的對應 | 擔任角色 |
|---|---|---|
| **Linode VM** | 任何雲端 / DGX Spark / 本地 PC | 提供持久執行環境 |
| **Docker** | NVIDIA OpenShell + k3s | 提供 agent 的隔離容器 |
| **docker-compose.yml** | NemoClaw onboarding YAML | 宣告式部署 agent |
| **Python script (agent)** | OpenClaw agent | 真正執行任務的工作者 |
| **`.env`** | NemoClaw policy + credentials | 集中管理金鑰、設定 |
| **SQLite (volume)** | NemoClaw 內建狀態儲存 | agent 跨重啟的記憶 |
| **NVIDIA Build API** | 本地 Nemotron model | LLM 推理端 |
| **Telegram Bot** | OpenClaw 通訊整合（如 Telegram、Slack） | agent 與外界溝通的通道 |
| **(尚未實作) Privacy Router** | NemoClaw Privacy Router | 規則化路由：敏感→本地、其他→雲端 |
| **(尚未實作) bubblewrap / gVisor** | OpenShell sandbox | 細粒度沙箱（可選升級） |

---

## 四、完整建置步驟（已完成）

### Step 1：開 Linode 主機

- 方案：Nanode 1 GB（$5/月）
- 區域：Tokyo / Osaka（亞洲低延遲）
- 映像：Ubuntu 24.04 LTS
- 取得：公開 IP、root 密碼

> 📝 **記錄位置**：`secrets/linode.local.md`（gitignored）

### Step 2：清理既有環境

主機原本跑著舊專案 (<your-org> stack + gitlab-runner)，需先回收資源：

```bash
# 停掉並移除舊容器、映像、volume
docker system prune -a --volumes -f
docker volume prune -a -f

# 移除其他不用的服務
apt-get purge gitlab-runner gitlab-runner-helper-images
systemctl mask packagekit          # 停掉自動更新背景服務

# 清快取
journalctl --vacuum-size=100M
apt-get clean
rm -rf /root/.vscode-server /root/projects
```

**回收成果**：
- 磁碟：14 GB → 6.7 GB（省 7.3 GB）
- 可用 RAM：371 MB → 516 MB

### Step 3：驗證主機環境

```bash
docker --version          # 27.2.0
docker compose version    # v2.29.2
free -h                   # 確認有 500 MB+ 可用
df -h /                   # 確認有 10 GB+ 可用
```

### Step 4：申請外部服務憑證

- **NVIDIA Build API Key**：https://build.nvidia.com/ → API Key
- **Telegram Bot**：BotFather → `/newbot` → 取得 Token
- **Telegram Chat ID**：對 bot 講一句話 → `https://api.telegram.org/bot<TOKEN>/getUpdates` → 找 `chat.id`

填入 `secrets/linode.local.md`，不要上 git。

### Step 5：在本機準備程式碼

```
~/agentry/agents\
├── .env             ← 從 .env.example 複製並填入真實值
├── .env.example
├── docker-compose.yml
└── news_digest\
    ├── Dockerfile
    ├── requirements.txt
    └── *.py
```

### Step 6：SCP 上傳到 Linode

```powershell
# Windows PowerShell（使用 PuTTY 的 pscp）
& "C:\Program Files\PuTTY\pscp.exe" -pw <password> -r `
    ~/agentry/agents\news_digest `
    ~/agentry/agents\docker-compose.yml `
    ~/agentry/agents\.env `
    root@<linode-ip>:/root/agents/
```

### Step 7：在 Linode 上 build 並啟動

```bash
ssh root@<linode-ip>
cd /root/agents
docker compose build news_digest    # 約 10 秒（cache 後）
docker compose up -d news_digest
docker compose logs news_digest -f  # 看實時 log
```

### Step 8：驗證

```bash
# 1. 容器是否運行
docker ps --filter name=nemoclaw_news_digest

# 2. 資源用量
docker stats --no-stream nemoclaw_news_digest

# 3. 是否成功推播
docker logs nemoclaw_news_digest 2>&1 | grep "Sent"
```

預期：Telegram 收到第一條摘要訊息。

---

## 五、安全注意事項

| 項目 | 現況 | 建議下一步 |
|---|---|---|
| SSH 認證 | root + 密碼 | 改 SSH key + 停用密碼登入 |
| 防火牆 | ufw 已啟，僅放行 SSH | Agent 2 上線時開 8080 |
| Docker daemon 暴露 | 僅本機 socket | 維持，不要開 TCP port |
| `.env` 機敏資訊 | 純文字檔，root 可讀 | 之後改用 Linode metadata 或 Docker secret |
| API key 外洩風險 | NVIDIA + Telegram tokens 在 `.env` | 撤換流程：取消舊 key → 改 `.env` → restart 容器 |

---

## 六、目前進度與下一步

### 已完成

- [x] Linode 主機就緒、清理乾淨
- [x] Docker + Docker Compose 可用
- [x] NVIDIA Build / Telegram bot 憑證驗證通過
- [x] Agent 1（news_digest）部署完成、實際推播成功
- [x] 容器資源限制生效（30 MB / 150 MB）

### 接下來

- [ ] **b.** 把 `DIGEST_RUN_ON_START=false` 關掉重啟自動觸發
- [ ] **c.** 切到 git workflow（私有 repo + Linode 改 `git pull`）
- [ ] **d.** 建 Agent 2（GitHub PR 審查員）
- [ ] **e.** 建 Agent 3（私密筆記 RAG，含 Privacy Router 概念）
- [ ] 升級安全性（SSH key、停密碼登入）
- [ ] 視需求升級主機方案（8 GB 才能跑真正的 NemoClaw）

---

## 七、相關文件索引

- [mini-agent-test-plan.md](./mini-agent-test-plan.md) — 三個 agent 的完整測試計畫
- [agent-1-news-digest.md](./agent-1-news-digest.md) — Agent 1 程式結構與功能說明
- `../secrets/linode.local.md` — 連線資訊（本機限定）
- `../task_goal.txt` — 原始任務目標
