"""News agent tools.

Reads news_digest's DB (mounted read-only at /news_digest_db) for sent history.
Fetches RSS live via feedparser. Re-summarises via shared LLM client.
"""
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import feedparser

import usage_tracker

log = logging.getLogger("tools")

# Read news_digest DB
DIGEST_DB_PATH = os.environ.get("NEWS_DIGEST_DB_PATH", "/news_digest_db/digest.db")

TECH_RSS  = [u.strip() for u in os.environ.get("TECH_RSS_FEEDS", "").split(",") if u.strip()]
WORLD_RSS = [u.strip() for u in os.environ.get("WORLD_RSS_FEEDS", "").split(",") if u.strip()]


@contextmanager
def _digest_conn():
    c = sqlite3.connect(f"file:{DIGEST_DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


# ---- list_recent_digests ----

def list_recent_digests(days: int = 7) -> dict:
    """How many items were sent each day in the last N days, by source."""
    try:
        days = int(days)
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        with _digest_conn() as c:
            rows = c.execute(
                "SELECT substr(sent_at, 1, 10) AS day, source, COUNT(*) AS n "
                "FROM sent_items WHERE sent_at >= ? "
                "GROUP BY day, source ORDER BY day DESC, n DESC",
                (cutoff,),
            ).fetchall()
            items = [dict(r) for r in rows]
            total = c.execute(
                "SELECT COUNT(*) AS n FROM sent_items WHERE sent_at >= ?",
                (cutoff,),
            ).fetchone()
        return {"days": days, "total_items": total["n"], "by_day_source": items}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


# ---- search_recent_news ----

def search_recent_news(keyword: str, days: int = 14, limit: int = 20) -> dict:
    """Substring (case-insensitive) search in titles of sent items."""
    try:
        days  = int(days); limit = int(limit)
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
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


# ---- fetch_fresh_rss ----

def fetch_fresh_rss(category: str = "tech", max_items: int = 6) -> dict:
    """Live RSS fetch. category: 'tech' or 'world'. Returns titles + links, no DB write."""
    max_items = int(max_items)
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
                    "source": source,
                    "title":  entry.get("title", "").strip(),
                    "url":    entry.get("link", ""),
                    "summary": (entry.get("summary", "") or "")[:300],
                })
        except Exception as e:
            items.append({"error": f"{url}: {e}"})
    return {"category": category, "feeds": len(feeds), "count": len(items), "items": items[:max_items * 2]}


# ---- re_summarize ----

def re_summarize(title: str, content: str, style: str | None = None) -> dict:
    """Re-summarise an article. style: optional override e.g. 'one bullet only'."""
    from llm_client import LLMClient
    sys_prompt = (
        "你是繁中新聞摘要員。請依下方要求對文章寫摘要。直接給文字、不要前言。"
    )
    user_prompt = (
        f"標題：{title}\n\n內文：{content[:2000]}\n\n"
        f"摘要風格：{style or '1-2 句、最多 80 字、繁中'}"
    )
    try:
        llm = LLMClient()
        resp = llm.chat([{"role": "system", "content": sys_prompt},
                         {"role": "user", "content": user_prompt}],
                        max_tokens=200, temperature=0.3)
        return {"title": title, "summary": resp.content, "style": style}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


# ---- list_sources ----

def list_sources() -> dict:
    return {
        "tech_rss":  TECH_RSS,
        "world_rss": WORLD_RSS,
        "schedule":  os.environ.get("DIGEST_SCHEDULE_CRON", "0 7 * * *") + " (Asia/Taipei)",
        "include_arxiv": os.environ.get("DIGEST_INCLUDE_ARXIV", "false"),
    }


# ---- get_api_usage ----

def get_api_usage(days: int = 7) -> dict:
    return usage_tracker.stats(days=int(days))


REGISTRY = {
    "list_recent_digests": list_recent_digests,
    "search_recent_news":  search_recent_news,
    "fetch_fresh_rss":     fetch_fresh_rss,
    "re_summarize":        re_summarize,
    "list_sources":        list_sources,
    "get_api_usage":       get_api_usage,
}


def execute(name: str, args: dict) -> dict:
    fn = REGISTRY.get(name)
    if not fn:
        return {"error": f"unknown tool: {name}"}
    try:
        return fn(**args)
    except Exception as e:
        log.exception("Tool %s failed", name)
        return {"error": f"{type(e).__name__}: {e}"}
