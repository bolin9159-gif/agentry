# agentry — Personal Multi-Agent Platform on a 1 GB Cloud VM

A production-style learning project: **5 AI agents** (3 cron / webhook-driven "weak" agents + 2 conversational "strong" agents) running together on a single $5/month Linode Nanode, with **built-in loop prevention**, **per-call token usage tracking**, and **zero inbound network exposure** via Cloudflare Tunnel.

> This repo is the **public, redacted** version of my personal agent stack. The same code is what I run in production for my own daily news digest, English-learning bot, and GitLab MR reviewer.

---

## Highlights

| Capability | Where to look |
|---|---|
| **Two-tier agent architecture** — fixed pipeline (weak) vs. LLM tool-use (strong) | `agents/mr_agent/` (strong) vs. `agents/mr_reviewer/` (weak) |
| **Agent loop prevention** — repeat tool-call detection + hard iteration limit | [`agents/mr_agent/agent.py`](agents/mr_agent/agent.py) — `_call_sig()` + `MAX_ITERATIONS` |
| **Token budget guards** — per-tool result truncation, per-agent usage logging | [`agents/_shared/usage_tracker.py`](agents/_shared/usage_tracker.py) |
| **Zero-trust networking** — no inbound port (not even SSH-exposed); all traffic via Cloudflare Tunnel | [`agents/docker-compose.yml`](agents/docker-compose.yml) + [`agents/nginx/`](agents/nginx/) |
| **Cost-conscious deployment** — 7 containers in 1 GB RAM (~$5/month) | [`docs/nemoclaw-cloud-setup.md`](docs/nemoclaw-cloud-setup.md) |
| **Full architecture documentation** | [`docs/architecture-overview.md`](docs/architecture-overview.md) (~25 KB) |

---

## The 5 Agents

| Agent | Type | Trigger | Purpose |
|---|---|---|---|
| `news_digest` | Weak | Daily cron `07:00` Asia/Taipei | RSS / arXiv → LLM summary → Telegram |
| `english_learner` | Weak | Daily cron `05:00` + Web UI | Theme-based vocab generation with SRS flashcards |
| `mr_reviewer` | Weak | GitLab `merge_request` webhook | Auto-review opened MRs, post Markdown comment |
| `mr_agent` | **Strong** | Telegram conversation | 7-tool LLM agent for GitLab ops (assign reviewer, fetch diff, post comment, etc.) |
| `news_agent` | **Strong** | Telegram conversation | Conversational news search + usage queries |

**Weak vs. Strong** is my own internal classification:
- **Weak agent** = fixed pipeline (cron / webhook fires → LLM produces content → side effect). No tool-use, no decision branching.
- **Strong agent** = LLM picks tools, iterates, decides when to stop. Has loop prevention.

---

## Agent Loop Prevention — Real Code

The most important production lesson from this project is **how to keep a tool-using LLM agent from spinning forever or burning tokens**. Three layers, all visible in [`agents/mr_agent/agent.py`](agents/mr_agent/agent.py):

```python
MAX_ITERATIONS  = int(os.environ.get("AGENT_MAX_ITERATIONS", "8"))
TOOL_RESULT_MAX = int(os.environ.get("AGENT_TOOL_RESULT_MAX_CHARS", "6000"))


def _call_sig(tool_calls):
    """Signature of a tool-call set; identical signature on consecutive
    iterations means the LLM is stuck calling the same thing."""
    return tuple(sorted(
        (tc.get("function", {}).get("name", ""),
         tc.get("function", {}).get("arguments", ""))
        for tc in tool_calls
    ))


def run(chat_history):
    messages = [{"role": "system", "content": prompts.SYSTEM_PROMPT}, *chat_history]
    last_sig = None

    for i in range(MAX_ITERATIONS):                # ← Layer 1: hard cap
        resp = llm.chat(messages, tools=TOOL_SPECS, ...)
        if not resp.tool_calls:
            return {"content": resp.content, ...}  # natural finish

        sig = _call_sig(resp.tool_calls)
        if sig == last_sig:                        # ← Layer 2: repeat detection
            final = llm.chat(messages, tools=None, ...)  # force final answer
            return {"content": final.content or "(LLM stuck — please rephrase)", ...}
        last_sig = sig

        for tc in resp.tool_calls:
            result_json = json.dumps(execute(tc), ...)
            if len(result_json) > TOOL_RESULT_MAX:  # ← Layer 3: result truncation
                result_json = result_json[:TOOL_RESULT_MAX] + ' ..."truncated":true}'
            messages.append({"role": "tool", "content": result_json, ...})

    return {"content": "⚠️ MAX_ITERATIONS reached", ...}
```

Three layers, in order of cost they prevent:

1. **Hard iteration cap** (`MAX_ITERATIONS=8`) — prevents pathological runaway, the cheapest possible circuit breaker.
2. **Repeat tool-call detection** (`_call_sig`) — catches the common failure mode where the LLM keeps calling the same tool with the same args because it can't interpret the result. We force a final answer with `tools=None` instead of letting it eat more turns.
3. **Per-tool-result truncation** (`TOOL_RESULT_MAX=6000`) — keeps a single tool returning a 500 KB blob from blowing up the context window on the *next* turn.

Plus every LLM call logs `prompt_tokens / completion_tokens / total_tokens / duration_ms` to a shared SQLite DB (`api_usage.db`), so you can see exactly which agent is burning your monthly free tier.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  Linode Nanode 1 GB  (Ubuntu 24.04)                              │
│                                                                  │
│  Docker Compose (project "agents")                               │
│  ┌─────────────────────┐  ┌──────────────────────┐               │
│  │ news_digest         │  │ english_learner      │               │
│  │ (cron worker)       │  │ (FastAPI + cron)     │               │
│  │ SQLite digest.db    │  │ SQLite learner.db    │               │
│  └─────────────────────┘  └──────────┬───────────┘               │
│                                      │ :8000 (HTTP)              │
│                                      ▼                           │
│  ┌─────────────────────┐  ┌──────────────────────┐               │
│  │ nginx               │◄─┤ mr_reviewer  (8000)  │               │
│  │ (reverse proxy)     │  │ (GitLab webhook)     │               │
│  └────────┬────────────┘  └──────────────────────┘               │
│           │ :80                                                  │
│           ▼                                                      │
│  ┌─────────────────────┐                                         │
│  │ cloudflared         │   outbound QUIC                         │
│  │ (zero inbound port) │   tunnel: agentry-stack                 │
│  └─────────────────────┘                                         │
│                                                                  │
│  ┌─────────────────────┐  ┌──────────────────────┐               │
│  │ mr_agent            │  │ news_agent           │               │
│  │ (Telegram long-poll)│  │ (Telegram long-poll) │               │
│  │ SQLite agent.db     │  │ shared usage.db      │               │
│  └─────────────────────┘  └──────────────────────┘               │
└──────────────────────────────────────────────────────────────────┘
   external deps:
     - LLM inference  →  NVIDIA Build API  (https://integrate.api.nvidia.com)
     - Telegram Bot API  →  https://api.telegram.org
     - GitLab API + webhook
     - RSS / arXiv
```

**Design principles:**
- No inbound ports open (not even SSH-bound publicly); all web traffic ingresses via Cloudflare Tunnel (outbound-only).
- LLM inference is outsourced — the VM has no GPU, so the agents call a hosted inference API.
- State lives in per-agent SQLite (no shared DB service to operate).
- Each container is RAM-capped (`mem_limit: 150m` typical) to fit 7 containers in 1 GB.

Full diagram, per-agent flow, prompt design, and SRS algorithm details are in [`docs/architecture-overview.md`](docs/architecture-overview.md).

---

## Documentation

| Doc | What's in it |
|---|---|
| [`docs/architecture-overview.md`](docs/architecture-overview.md) | High-level architecture, per-agent design, deployment topology, future roadmap |
| [`docs/agent-mr.md`](docs/agent-mr.md) | MR stack design — `mr_reviewer` (weak) + `mr_agent` (strong) |
| [`docs/agent-news.md`](docs/agent-news.md) | News stack design — `news_digest` + `news_agent` |
| [`docs/agent-english-learner.md`](docs/agent-english-learner.md) | English learner — vocab generation, SRS, Web UI |
| [`docs/nemoclaw-cloud-setup.md`](docs/nemoclaw-cloud-setup.md) | Cloud setup (Linode + Cloudflare Tunnel) — repeatable from-zero guide |
| [`docs/usage-tracking.md`](docs/usage-tracking.md) | Per-agent token usage DB schema and daily report design |
| [`docs/news-agent-hermes-migration/`](docs/news-agent-hermes-migration/) | WIP planning docs for migrating `news_agent` to the Hermes agent framework |

---

## Quick Start (local)

```bash
# 1. Clone
git clone https://github.com/bolin9159-gif/agentry.git
cd agentry/agents

# 2. Configure
cp .env.example .env
#  → edit .env with your own:
#     - NVIDIA Build API key (or any OpenAI-compatible LLM endpoint)
#     - Telegram bot tokens (one per "strong" agent)
#     - GitLab token + webhook secret (only if you want mr_reviewer / mr_agent)

# 3. Run
docker compose up -d

# 4. Check logs
docker compose logs -f news_digest
```

For cloud deployment (Linode + Cloudflare Tunnel), see [`docs/nemoclaw-cloud-setup.md`](docs/nemoclaw-cloud-setup.md).

---

## Tech Stack

**Language / Framework**: Python 3.12 · FastAPI · APScheduler
**LLM / Inference**: NVIDIA Build API (Llama 3.3 70B) · openai-compatible chat completion
**Storage**: SQLite (WAL mode) · per-agent isolated DB
**Infra**: Docker · Docker Compose · nginx · Cloudflare Tunnel · Linode Nanode (Ubuntu 24.04)
**External APIs**: Telegram Bot API · GitLab API · RSS / arXiv

---

## Status

- ✅ All 5 agents are running in production (my personal infra) since early 2025
- ✅ `news_digest` and `english_learner` send daily messages reliably
- 🔄 `news_agent` → Hermes framework migration is **planned but not started** (see `docs/news-agent-hermes-migration/`)
- 📋 Future: add a real `privacy_router` between strong agents and the external LLM for selective on-prem inference (currently routes everything to the cloud)

---

## License

MIT — see [`LICENSE`](LICENSE).

This is a personal learning project; design ideas and code are public so others can borrow patterns. Don't use it as-is in commercial production without reviewing the security and observability gaps.
