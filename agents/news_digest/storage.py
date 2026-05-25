import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_PATH = os.environ.get("DB_PATH", "digest.db")


def init_db():
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS sent_items (
                item_id    TEXT PRIMARY KEY,
                source     TEXT NOT NULL,
                title      TEXT NOT NULL,
                url        TEXT,
                sent_at    TEXT NOT NULL
            )
        """)


@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def is_sent(item_id: str) -> bool:
    with _conn() as c:
        row = c.execute("SELECT 1 FROM sent_items WHERE item_id = ?", (item_id,)).fetchone()
        return row is not None


def mark_sent(item_id: str, source: str, title: str, url: str):
    with _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO sent_items (item_id, source, title, url, sent_at) VALUES (?, ?, ?, ?, ?)",
            (item_id, source, title, url, datetime.utcnow().isoformat()),
        )


def count_sent() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM sent_items").fetchone()[0]
