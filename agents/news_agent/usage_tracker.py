"""Cross-agent API usage logger. All agents share one SQLite DB at USAGE_DB_PATH
(typically /usage/api_usage.db on a mounted volume). Best-effort: failures here
never break the caller."""
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

log = logging.getLogger("usage")
USAGE_DB_PATH = os.environ.get("USAGE_DB_PATH", "/usage/api_usage.db")


@contextmanager
def _conn():
    c = sqlite3.connect(USAGE_DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    try:
        with _conn() as c:
            c.execute("PRAGMA journal_mode = WAL")
            c.execute("""
                CREATE TABLE IF NOT EXISTS api_calls (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts                TEXT NOT NULL,
                    agent             TEXT NOT NULL,
                    model             TEXT,
                    prompt_tokens     INTEGER DEFAULT 0,
                    completion_tokens INTEGER DEFAULT 0,
                    total_tokens      INTEGER DEFAULT 0,
                    duration_ms       INTEGER,
                    succeeded         INTEGER DEFAULT 1,
                    error             TEXT
                )
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_ts    ON api_calls(ts)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_agent ON api_calls(agent)")
    except Exception as e:
        log.warning("usage init failed: %s", e)


def log_call(agent: str, model: str, usage: dict | None,
             duration_ms: int, succeeded: bool = True, error: str | None = None):
    try:
        u = usage or {}
        with _conn() as c:
            c.execute(
                "INSERT INTO api_calls (ts, agent, model, prompt_tokens, completion_tokens, "
                "total_tokens, duration_ms, succeeded, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.utcnow().isoformat(),
                    agent, model,
                    int(u.get("prompt_tokens", 0) or 0),
                    int(u.get("completion_tokens", 0) or 0),
                    int(u.get("total_tokens", 0) or 0),
                    int(duration_ms),
                    1 if succeeded else 0,
                    error,
                ),
            )
    except Exception as e:
        log.warning("usage log_call failed: %s", e)


def stats(days: int = 7) -> dict:
    try:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        with _conn() as c:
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
                "COALESCE(SUM(total_tokens),0) AS total_tk, "
                "COALESCE(SUM(prompt_tokens),0) AS in_tk, "
                "COALESCE(SUM(completion_tokens),0) AS out_tk, "
                "COALESCE(SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END),0) AS failures "
                "FROM api_calls WHERE ts >= ? GROUP BY agent ORDER BY total_tk DESC",
                (cutoff,),
            ).fetchall()
        return {"days": days, "overall": dict(ov) if ov else {},
                "by_agent": [dict(r) for r in per]}
    except Exception as e:
        return {"days": days, "error": str(e), "overall": {}, "by_agent": []}


def format_summary(stats_data: dict, detailed: bool = True) -> str:
    days  = stats_data.get("days", 0)
    ov    = stats_data.get("overall") or {}
    total = ov.get("total_tk", 0); calls = ov.get("calls", 0); fail = ov.get("failures", 0)
    head  = (f"📊 過去 {days} 天 API 用量\n"
             f"• 總 tokens：{total:,}\n"
             f"• 呼叫次數：{calls:,}（失敗 {fail}）\n")
    if not detailed:
        return head + "\nNVIDIA dashboard：https://build.nvidia.com/"
    body = "\n📋 分 agent 明細：\n"
    for a in stats_data.get("by_agent", []):
        body += f"• {a['agent']}：{a['total_tk']:,} tokens / {a['calls']} calls"
        if a.get("failures"): body += f" ⚠️{a['failures']} fail"
        body += "\n"
    body += "\n（自累計；確切剩餘額度請看 https://build.nvidia.com/）"
    return head + body
