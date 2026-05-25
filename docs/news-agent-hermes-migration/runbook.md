# SSH Runbook — Phase 1 cleanup + Phase 3 deploy

> **目的**：把舊 `nemoclaw_news_agent` 從 Linode 下線、部署新版 `hermes_news`。
>
> **執行方式**：每段指令請**逐段貼上、看完輸出再貼下一段**。任何輸出不符預期就停下回報。
>
> **連線資訊**：見 `secrets/linode.local.md`（gitignored）。本機 PowerShell 用 `pscp` / `plink`；macOS / Linux 用 `ssh` / `scp`。

---

## 前置：本機 commit 與 push

```powershell
cd ~/agentry
git status            # 確認只有 agents/hermes_news/、agents/docker-compose.yml、agents/.env.example、docs/news-agent-hermes-migration/ 變更
git log --oneline -5  # 確認上一個 commit 是 hermes migration 相關
git push              # 推到遠端（或對應 GitLab 私倉）
```

---

## Phase 1.1–1.3 — 在 Linode 上備份舊資料（Q3=A）

```powershell
# 1) 在本機建備份目錄
mkdir -Force ~/agentry/backup\news_agent_pre_hermes
cd ~/agentry/backup\news_agent_pre_hermes

# 2) 找到舊 news_agent 的 SQLite 檔在 Linode 上的實體路徑
ssh root@<linode-ip> "docker volume inspect agents_news_agent_data --format '{{ .Mountpoint }}'"
# 預期輸出：/var/lib/docker/volumes/agents_news_agent_data/_data
# 若 stack 名不同（例如 nemoclaw_news_agent_data），用該名替換

# 3) 拉 DB + 容器當下的 inspect 設定（萬一未來要 forensic）
scp root@<linode-ip>:/var/lib/docker/volumes/agents_news_agent_data/_data/agent.db .
ssh root@<linode-ip> "docker inspect nemoclaw_news_agent" > nemoclaw_news_agent.inspect.json
ssh root@<linode-ip> "docker logs --tail 500 nemoclaw_news_agent" > nemoclaw_news_agent.tail500.log

# 4) 驗備份檔可讀
python -c "import sqlite3; c=sqlite3.connect('agent.db'); print(c.execute('SELECT name FROM sqlite_master WHERE type=\"table\"').fetchall())"
# 預期：[('conversation',), ('tg_offset',)]

# 5) 額外保險：把對話歷史導出成 JSON
python -c "import sqlite3,json; c=sqlite3.connect('agent.db'); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('SELECT * FROM conversation ORDER BY id').fetchall()], ensure_ascii=False, indent=2))" > conversation.json
```

✅ 出現以上預期輸出才繼續。任何 `No such file` / `No such container` 立刻停。

---

## Phase 1.4–1.7 — 在 Linode 刪舊容器 + image

```bash
# SSH 進主機
ssh root@<linode-ip>

# 1) 看當前 7 個容器狀態（基準對比用）
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Image}}"
free -h

# 2) 停 + 刪 container
docker stop nemoclaw_news_agent
docker rm nemoclaw_news_agent

# 3) 找 image 名稱（compose build 出來的名字通常是 agents-news_agent 或 agents_news_agent）
docker images | grep news_agent

# 4) 刪 image（替換成上一步看到的真實名稱）
docker rmi agents-news_agent

# 5) 確認 RAM 回收
free -h     # 應比刪除前多 ~80 MB available
docker ps   # 應只剩 6 個容器
```

✅ Telegram 對 `@<your-news-bot>` 講「test」應**完全沒有回應**（驗證真的下線了）。

---

## Phase 3.1–3.4 — 拉新 code + build + 啟動 hermes_news

```bash
# 仍在 Linode SSH session 內
cd /root/nemoclaw-practice    # 或實際的 repo 路徑

# 1) 拉新 commit
git pull

# 2) 確認新檔到位
ls agents/hermes_news/
# 預期：Dockerfile, README.md, config/, entrypoint.sh, mcp_server.py, requirements.txt

# 3) 確認 .env 已含必要變數（不會印出值、只看 key）
grep -E "^(LLM_API_KEY|NEWS_AGENT_TELEGRAM_BOT_TOKEN|AGENT_OWNER_CHAT_ID|TECH_RSS_FEEDS|WORLD_RSS_FEEDS)=" agents/.env | cut -d= -f1
# 預期全部 5 行都列出

# 4) 先 build（這步會花最久——install.sh 可能跑 1–5 分鐘）
cd agents
docker compose build hermes_news 2>&1 | tee /tmp/hermes_build.log

# ⚠️ 如果 build 失敗（極可能：install.sh 互動式 / curl URL 變 / hermes binary 不在 PATH），
# 把 /tmp/hermes_build.log 最後 100 行貼回給我修。不要硬上。

# 5) build 成功才 up
docker compose up -d hermes_news

# 6) 立刻盯 log 看啟動行為
docker logs hermes_news -f
# 看不到 error / panic / "command not found" 才繼續
# Ctrl-C 退出 log（容器照跑）
```

---

## Phase 3.5–3.7 — 健康檢查

```bash
# 1) 容器跑起來
docker ps --filter name=hermes_news --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
# 預期：Status = Up ...，Ports 欄空白（不應該開任何 port）

# 2) RAM 占用
docker stats --no-stream hermes_news
# 看 MEM USAGE 欄；預期 < 300m

# 3) 整機 RAM 還剩多少
free -h
# Available 應 ≥ 80 MB（如果太緊要警惕）

# 4) 不該開 port
ss -tlnp | grep -v sshd
# 預期不應看到 hermes_news 容器 listen 任何 port

# 5) Telegram smoke test
# 用 owner Telegram 帳號對 @<your-news-bot> 講：「/help」
# 預期：bot 有回應（內容可能不對，但要有反應）
# 若 30 秒內沒任何回應，回 log 查
docker logs hermes_news --tail 100
```

---

## 接下來 — 進 validation-scripts.md

容器活著之後，跑 [validation-scripts.md](./validation-scripts.md) 的 R1 / R2 / R6 三個驗證，確認阻塞風險的真實狀況，再決定是否進 Phase 4 完整 feature-parity 驗收。

---

## 緊急 rollback（任何階段卡死都可以走）

```bash
# 1) 停新版
docker stop hermes_news
docker rm hermes_news

# 2) 回到舊 commit
cd /root/nemoclaw-practice
git log --oneline | head    # 找 hermes migration 開始前最後一個 commit
git checkout <good-commit> -- agents/news_agent agents/docker-compose.yml

# 3) 還原舊 DB（如果有備份）
scp <local>/backup/news_agent_pre_hermes/agent.db root@<linode-ip>:/var/lib/docker/volumes/agents_news_agent_data/_data/

# 4) build + up 舊版
cd agents
docker compose build news_agent
docker compose up -d news_agent

# 5) 驗 Telegram bot 有回應
docker logs nemoclaw_news_agent --tail 50
```

預計 rollback 時間：**15–30 分鐘**。

---

## 不要做的事

- 不要 `docker volume rm news_agent_data`（觀察期過了才能砍）
- 不要 `docker system prune` 帶 `-a --volumes`（會吃掉其他 agent 的 image / volume）
- 不要在 Linode 上手動 `pip install hermes-agent` 或 `~/.hermes/` 操作 — 全部走 docker
- 不要在 build 失敗時加 `--no-cache` 硬重跑，先看 log 找原因
