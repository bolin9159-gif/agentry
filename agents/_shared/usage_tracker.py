"""Cross-agent API usage logger. Each agent gets a copy of this file (in its own
folder via build-time COPY). All agents write to the same SQLite DB mounted at
USAGE_DB_PATH (typically /usage/api_usage.db on a shared docker volume).

Logging is best-effort: never lets a failure here break the calling code.
"""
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
    """Create table (WAL mode for concurrent writes from multiple containers)."""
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
        log.warning("usage init failed (non-fatal): %s", e)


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
                    agent,
                    model,
                    int(u.get("prompt_tokens", 0) or 0),
                    int(u.get("completion_tokens", 0) or 0),
                    int(u.get("total_tokens", 0) or 0),
                    int(duration_ms),
                    1 if succeeded else 0,
                    error,
                ),
            )
    except Exception as e:
        # logging must NEVER break the caller
        log.warning("usage log_call failed (non-fatal): %s", e)


def stats(days: int = 7) -> dict:
    """Aggregate stats for the past N days (UTC). Returns dict with overall + by_agent."""
    try:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        with _conn() as c:
            overall_row = c.execute(
                "SELECT COUNT(*) AS calls, "
                "       COALESCE(SUM(prompt_tokens),0)     AS in_tk, "
                "       COALESCE(SUM(completion_tokens),0) AS out_tk, "
                "       COALESCE(SUM(total_tokens),0)      AS total_tk, "
                "       COALESCE(SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END),0) AS failures "
                "FROM api_calls WHERE ts >= ?",
                (cutoff,),
            ).fetchone()
            per_agent = c.execute(
                "SELECT agent, COUNT(*) AS calls, "
                "       COALESCE(SUM(total_tokens),0) AS total_tk, "
                "       COALESCE(SUM(prompt_tokens),0) AS in_tk, "
                "       COALESCE(SUM(completion_tokens),0) AS out_tk, "
                "       COALESCE(SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END),0) AS failures "
                "FROM api_calls WHERE ts >= ? GROUP BY agent ORDER BY total_tk DESC",
                (cutoff,),
            ).fetchall()
        return {
            "days": days,
            "overall": dict(overall_row) if overall_row else {},
            "by_agent": [dict(r) for r in per_agent],
        }
    except Exception as e:
        log.warning("usage stats failed: %s", e)
        return {"days": days, "error": str(e), "overall": {}, "by_agent": []}


def format_summary(stats_data: dict, detailed: bool = True) -> str:
    """Render a human-readable summary suitable for Telegram."""
    days = stats_data.get("days", 0)
    overall = stats_data.get("overall") or {}
    total = overall.get("total_tk", 0)
    calls = overall.get("calls", 0)
    failures = overall.get("failures", 0)

    head = f"📊 過去 {days} 天 API 用量\n"
    head += f"• 總 tokens：{total:,}\n"
    head += f"• 呼叫次數：{calls:,}（失敗 {failures}）\n"

    if not detailed:
        return head + "\n（dashboard 連結：https://build.nvidia.com/）"

    body = "\n📋 分 agent 明細：\n"
    for a in stats_data.get("by_agent", []):
        body += (
            f"• {a['agent']}：{a['total_tk']:,} tokens / "
            f"{a['calls']} calls"
        )
        if a.get("failures"):
            body += f" ⚠️{a['failures']} fail"
        body += "\n"

    body += (
        "\n（NVIDIA Build 沒公開「剩餘額度」API，"
        "上面是我們自己累計的。確切剩餘請看："
        "https://build.nvidia.com/）"
    )
    return head + body
