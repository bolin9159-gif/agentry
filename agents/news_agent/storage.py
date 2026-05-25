import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_PATH = os.environ.get("DB_PATH", "agent.db")


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS conversation (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id      INTEGER NOT NULL,
                role         TEXT NOT NULL,
                content      TEXT,
                tool_calls   TEXT,
                tool_call_id TEXT,
                created_at   TEXT NOT NULL
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_conv_chat ON conversation(chat_id, id)")
        c.execute("CREATE TABLE IF NOT EXISTS tg_offset (k TEXT PRIMARY KEY, v INTEGER NOT NULL)")


def get_offset() -> int:
    with conn() as c:
        r = c.execute("SELECT v FROM tg_offset WHERE k = 'last_update_id'").fetchone()
    return r["v"] if r else 0


def set_offset(v: int):
    with conn() as c:
        c.execute("INSERT INTO tg_offset (k, v) VALUES ('last_update_id', ?) "
                  "ON CONFLICT(k) DO UPDATE SET v = excluded.v", (v,))


def save_message(chat_id, role, content=None, tool_calls=None, tool_call_id=None):
    with conn() as c:
        c.execute(
            "INSERT INTO conversation (chat_id, role, content, tool_calls, tool_call_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (chat_id, role, content,
             json.dumps(tool_calls) if tool_calls else None,
             tool_call_id, datetime.utcnow().isoformat()),
        )


def get_recent_history(chat_id, max_messages=30):
    with conn() as c:
        rows = c.execute(
            "SELECT role, content, tool_calls, tool_call_id FROM conversation "
            "WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, max_messages),
        ).fetchall()
    msgs = []
    for r in reversed(rows):
        m = {"role": r["role"]}
        if r["content"] is not None: m["content"] = r["content"]
        if r["tool_calls"]:        m["tool_calls"] = json.loads(r["tool_calls"])
        if r["tool_call_id"]:      m["tool_call_id"] = r["tool_call_id"]
        msgs.append(m)
    return msgs


def clear_history(chat_id):
    with conn() as c:
        c.execute("DELETE FROM conversation WHERE chat_id = ?", (chat_id,))
