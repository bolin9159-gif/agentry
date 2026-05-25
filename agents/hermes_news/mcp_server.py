"""MCP server exposing news_agent's 6 tools to Hermes via stdio.

Re-implements agents/news_agent/{tools,llm_client,usage_tracker}.py in one
self-contained module, preserving the exact return-value structure each tool
emitted in commit 6974194 (see docs/news-agent-hermes-migration/feature-parity.md
section E).
"""
import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

import feedparser
import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

# Log to stderr — stdout is reserved for MCP protocol JSON-RPC traffic.
logging.basicConfig(level=logging.INFO, stream=__import__("sys").stderr,
                    format="%(asctime)s %(levelname)s mcp | %(message)s")
log = logging.getLogger("mcp_server")

AGENT_NAME      = os.environ.get("AGENT_NAME", "hermes_news")
DIGEST_DB_PATH  = os.environ.get("NEWS_DIGEST_DB_PATH", "/news_digest_db/digest.db")
USAGE_DB_PATH   = os.environ.get("USAGE_DB_PATH", "/usage/api_usage.db")
LLM_API_KEY     = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL    = os.environ.get("LLM_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
LLM_MODEL       = os.environ.get("LLM_MODEL", "meta/llama-3.3-70b-instruct")
LLM_TIMEOUT     = float(os.environ.get("LLM_TIMEOUT", "60"))
TECH_RSS        = [u.strip() for u in os.environ.get("TECH_RSS_FEEDS", "").split(",") if u.strip()]
WORLD_RSS       = [u.strip() for u in os.environ.get("WORLD_RSS_FEEDS", "").split(",") if u.strip()]


# ─── usage_tracker (cross-agent shared DB) ───────────────────────────────────

@contextmanager
def _usage_conn():
    c = sqlite3.connect(USAGE_DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def _usage_log(model, usage, duration_ms, succeeded=True, error=None):
    try:
        u = usage or {}
        with _usage_conn() as c:
            c.execute(
                "INSERT INTO api_calls (ts, agent, model, prompt_tokens, completion_tokens, "
                "total_tokens, duration_ms, succeeded, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.utcnow().isoformat(),
                    AGENT_NAME, model,
                    int(u.get("prompt_tokens", 0) or 0),
                    int(u.get("completion_tokens", 0) or 0),
                    int(u.get("total_tokens", 0) or 0),
                    int(duration_ms),
                    1 if succeeded else 0,
                    error,
                ),
            )
    except Exception as e:
        log.warning("usage log failed: %s", e)


def _usage_stats(days: int = 7) -> dict:
    try:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        with _usage_conn() as c:
            ov = c.execute(
                "SELECT COUNT(*) AS calls, "
                "COALESCE(SUM(prompt_tokens),0)     AS in_tk, "
                "COALESCE(SUM(completion_tokens),0) AS out_tk, "
                "COALESCE(SUM(total_tokens),0)      AS total_tk, "
                "COALESCE(SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END),0) AS failures "
                "FROM api_calls WHERE ts >= ?",
                (cutoff,),
            ).fetchone()
            per = c.execute(
                "SELECT agent, COUNT(*) AS calls, "
                "COALESCE(SUM(total_tokens),0)      AS total_tk, "
                "COALESCE(SUM(prompt_tokens),0)     AS in_tk, "
                "COALESCE(SUM(completion_tokens),0) AS out_tk, "
                "COALESCE(SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END),0) AS failures "
                "FROM api_calls WHERE ts >= ? GROUP BY agent ORDER BY total_tk DESC",
                (cutoff,),
            ).fetchall()
        return {"days": days, "overall": dict(ov) if ov else {},
                "by_agent": [dict(r) for r in per]}
    except Exception as e:
        return {"days": days, "error": str(e), "overall": {}, "by_agent": []}


# ─── llm_client (for re_summarize) ───────────────────────────────────────────

def _llm_chat(messages, max_tokens=200, temperature=0.3) -> str:
    """Sync LLM call mirroring news_agent's llm_client.chat; logs to shared usage DB."""
    payload = {"model": LLM_MODEL, "messages": messages,
               "max_tokens": max_tokens, "temperature": temperature}
    headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}
    t0 = time.time()
    try:
        r = httpx.post(f"{LLM_BASE_URL}/chat/completions",
                       headers=headers, json=payload, timeout=LLM_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        _usage_log(model=LLM_MODEL, usage=data.get("usage") or {},
                   duration_ms=int((time.time() - t0) * 1000), succeeded=True)
        return data["choices"][0]["message"].get("content", "") or ""
    except Exception as e:
        _usage_log(model=LLM_MODEL, usage=None,
                   duration_ms=int((time.time() - t0) * 1000),
                   succeeded=False, error=f"{type(e).__name__}: {e}")
        raise


# ─── digest DB (read-only mount) ─────────────────────────────────────────────

@contextmanager
def _digest_conn():
    c = sqlite3.connect(f"file:{DIGEST_DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


# ─── the 6 tools (return shapes MUST match feature-parity §E exactly) ────────

def t_list_recent_digests(days: int = 7) -> dict:
    days = int(days)
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    with _digest_conn() as c:
        rows = c.execute(
            "SELECT substr(sent_at, 1, 10) AS day, source, COUNT(*) AS n "
            "FROM sent_items WHERE sent_at >= ? "
            "GROUP BY day, source ORDER BY day DESC, n DESC",
            (cutoff,),
        ).fetchall()
        total = c.execute(
            "SELECT COUNT(*) AS n FROM sent_items WHERE sent_at >= ?",
            (cutoff,),
        ).fetchone()
    return {"days": days, "total_items": total["n"],
            "by_day_source": [dict(r) for r in rows]}


def t_search_recent_news(keyword: str, days: int = 14, limit: int = 20) -> dict:
    days = int(days); limit = int(limit)
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    pat = f"%{keyword.lower()}%"
    with _digest_conn() as c:
        rows = c.execute(
            "SELECT title, source, url, sent_at FROM sent_items "
            "WHERE LOWER(title) LIKE ? AND sent_at >= ? "
            "ORDER BY sent_at DESC LIMIT ?",
            (pat, cutoff, limit),
        ).fetchall()
    return {"keyword": keyword, "days": days, "count": len(rows),
            "matches": [dict(r) for r in rows]}


def t_fetch_fresh_rss(category: str, max_items: int = 6) -> dict:
    # Hard cap at 6 regardless of caller. The old news_agent code returned
    # `max_items * 2` (up to 12) on the theory the LLM would self-trim, but
    # Llama-3.3-70B doesn't reliably listen to "show at most N" prompts —
    # it just lists everything in the items array. Cap here so the format
    # rule in SOUL.md never has to be enforced by the LLM.
    max_items = min(int(max_items), 6)
    feeds = TECH_RSS if category == "tech" else WORLD_RSS
    if not feeds:
        return {"error": f"no feeds configured for category={category}"}
    items: list[dict] = []
    for url in feeds:
        try:
            feed = feedparser.parse(url)
            source = feed.feed.get("title", url)
            for entry in feed.entries[:max_items]:
                items.append({
                    "source":  source,
                    "title":   entry.get("title", "").strip(),
                    "url":     entry.get("link", ""),
                    "summary": (entry.get("summary", "") or "")[:300],
                })
        except Exception as e:
            items.append({"error": f"{url}: {e}"})
    items = items[:max_items]
    return {"category": category, "feeds": len(feeds),
            "count": len(items), "items": items}


def t_re_summarize(title: str, content: str, style: str | None = None) -> dict:
    sys_prompt = "你是繁中新聞摘要員。請依下方要求對文章寫摘要。直接給文字、不要前言。"
    user_prompt = (f"標題：{title}\n\n內文：{content[:2000]}\n\n"
                   f"摘要風格：{style or '1-2 句、最多 80 字、繁中'}")
    summary = _llm_chat(
        [{"role": "system", "content": sys_prompt},
         {"role": "user",   "content": user_prompt}],
        max_tokens=200, temperature=0.3,
    )
    return {"title": title, "summary": summary, "style": style}


def t_list_sources() -> dict:
    return {
        "tech_rss":  TECH_RSS,
        "world_rss": WORLD_RSS,
        "schedule":  os.environ.get("DIGEST_SCHEDULE_CRON", "0 7 * * *") + " (Asia/Taipei)",
        "include_arxiv": os.environ.get("DIGEST_INCLUDE_ARXIV", "false"),
    }


def t_get_api_usage(days: int = 7) -> dict:
    return _usage_stats(days=int(days))


# ─── MCP wiring ──────────────────────────────────────────────────────────────

server = Server("news_agent")

TOOL_DEFS = [
    Tool(
        name="list_recent_digests",
        description="Show how many items news_digest sent each day in the past N days, "
                    "grouped by source. Use this for 'how active was news this week'.",
        inputSchema={"type": "object",
                     "properties": {"days": {"type": "integer", "default": 7}}},
    ),
    Tool(
        name="search_recent_news",
        description="Substring case-insensitive search across recently-sent news titles.",
        inputSchema={"type": "object",
                     "properties": {
                         "keyword": {"type": "string"},
                         "days":    {"type": "integer", "default": 14},
                         "limit":   {"type": "integer", "default": 20},
                     },
                     "required": ["keyword"]},
    ),
    Tool(
        name="fetch_fresh_rss",
        description="Live RSS fetch (not from DB). category='tech' (HN, The Verge) or "
                    "'world' (BBC, Guardian). Use this for current headlines BEFORE the "
                    "next 07:00 digest. Prefer this over web_search/browser for news.",
        inputSchema={"type": "object",
                     "properties": {
                         "category":  {"type": "string", "enum": ["tech", "world"]},
                         "max_items": {"type": "integer", "default": 6},
                     },
                     "required": ["category"]},
    ),
    Tool(
        name="re_summarize",
        description="Re-summarise a given title+content via LLM. Optional style override "
                    "(e.g. 'one bullet only', 'aimed at non-tech reader').",
        inputSchema={"type": "object",
                     "properties": {
                         "title":   {"type": "string"},
                         "content": {"type": "string"},
                         "style":   {"type": "string"},
                     },
                     "required": ["title", "content"]},
    ),
    Tool(
        name="list_sources",
        description="Show configured RSS feed URLs and the digest cron schedule.",
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="get_api_usage",
        description="Show NVIDIA Build API usage tracked locally for the past N days "
                    "(across all agents). NVIDIA does not expose remaining credits; "
                    "this is our cumulative tally.",
        inputSchema={"type": "object",
                     "properties": {"days": {"type": "integer", "default": 7}}},
    ),
]

REGISTRY = {
    "list_recent_digests": t_list_recent_digests,
    "search_recent_news":  t_search_recent_news,
    "fetch_fresh_rss":     t_fetch_fresh_rss,
    "re_summarize":        t_re_summarize,
    "list_sources":        t_list_sources,
    "get_api_usage":       t_get_api_usage,
}


@server.list_tools()
async def _list_tools():
    return TOOL_DEFS


@server.call_tool()
async def _call_tool(name: str, arguments: dict):
    fn = REGISTRY.get(name)
    if not fn:
        result = {"error": f"unknown tool: {name}"}
    else:
        try:
            result = fn(**(arguments or {}))
        except Exception as e:
            log.exception("Tool %s failed", name)
            result = {"error": f"{type(e).__name__}: {e}"}
    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False, default=str))]


async def main():
    log.info("news_agent MCP server starting (agent=%s, model=%s)", AGENT_NAME, LLM_MODEL)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
