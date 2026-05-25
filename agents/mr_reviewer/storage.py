import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_PATH = os.environ.get("DB_PATH", "reviewer.db")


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
            CREATE TABLE IF NOT EXISTS reviewed_mrs (
                project_path TEXT NOT NULL,
                mr_iid       INTEGER NOT NULL,
                commit_sha   TEXT NOT NULL,
                reviewed_at  TEXT NOT NULL,
                PRIMARY KEY (project_path, mr_iid, commit_sha)
            )
        """)


def already_reviewed(project_path: str, mr_iid: int, commit_sha: str) -> bool:
    if not commit_sha:
        return False
    with conn() as c:
        row = c.execute(
            "SELECT 1 FROM reviewed_mrs WHERE project_path = ? AND mr_iid = ? AND commit_sha = ?",
            (project_path, mr_iid, commit_sha),
        ).fetchone()
    return row is not None


def mark_reviewed(project_path: str, mr_iid: int, commit_sha: str):
    with conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO reviewed_mrs (project_path, mr_iid, commit_sha, reviewed_at) "
            "VALUES (?, ?, ?, ?)",
            (project_path, mr_iid, commit_sha or "", datetime.utcnow().isoformat()),
        )
