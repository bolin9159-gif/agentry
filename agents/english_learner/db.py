import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

import local_time

DB_PATH = os.environ.get("DB_PATH", "learner.db")


SCHEMA = """
CREATE TABLE IF NOT EXISTS vocab (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    word           TEXT NOT NULL UNIQUE,
    phonetic       TEXT,
    pos            TEXT,
    definition_en  TEXT,
    definition_zh  TEXT,
    example_en     TEXT,
    example_zh     TEXT,
    theme          TEXT,
    difficulty     INTEGER,
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS srs (
    vocab_id        INTEGER PRIMARY KEY REFERENCES vocab(id),
    ease            REAL DEFAULT 2.5,
    interval_days   INTEGER DEFAULT 1,
    next_review     TEXT NOT NULL,
    reviews_total   INTEGER DEFAULT 0,
    reviews_correct INTEGER DEFAULT 0,
    last_reviewed   TEXT,
    status          TEXT DEFAULT 'learning'
);

CREATE TABLE IF NOT EXISTS daily_lesson (
    date             TEXT PRIMARY KEY,
    theme            TEXT,
    new_vocab_ids    TEXT,
    review_vocab_ids TEXT,
    completed        INTEGER DEFAULT 0,
    completed_at     TIMESTAMP
);

CREATE TABLE IF NOT EXISTS progress (
    metric      TEXT PRIMARY KEY,
    value       TEXT,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_srs_next_review ON srs(next_review);
CREATE INDEX IF NOT EXISTS idx_vocab_theme    ON vocab(theme);

CREATE TABLE IF NOT EXISTS chat_messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    role         TEXT NOT NULL,          -- user | assistant | tool
    content      TEXT,
    tool_calls   TEXT,                    -- JSON
    tool_call_id TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_id ON chat_messages(id);

CREATE TABLE IF NOT EXISTS active_practice (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,           -- 'cloze' | 'mcq'
    question     TEXT NOT NULL,
    choices      TEXT,                    -- JSON list for mcq, null for cloze
    answer       TEXT NOT NULL,           -- the correct answer (HIDDEN from LLM)
    translation  TEXT,                    -- Chinese translation (HIDDEN from LLM)
    vocab_id     INTEGER,
    created_at   TEXT NOT NULL,
    answered_at  TEXT,
    user_answer  TEXT,
    was_correct  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_practice_unanswered
    ON active_practice(answered_at, id);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with conn() as c:
        c.executescript(SCHEMA)
        # migration: add definition_en column if upgrading from older schema
        cols = [r["name"] for r in c.execute("PRAGMA table_info(vocab)").fetchall()]
        if "definition_en" not in cols:
            c.execute("ALTER TABLE vocab ADD COLUMN definition_en TEXT")


# --- vocab ---

def get_known_words() -> list[str]:
    with conn() as c:
        return [r["word"] for r in c.execute("SELECT word FROM vocab").fetchall()]


def insert_vocab(items: list[dict]) -> list[int]:
    """items: list of dicts with vocab fields. Returns list of inserted IDs
    (skipped if word already exists)."""
    today = local_time.today_str()
    inserted: list[int] = []
    with conn() as c:
        for it in items:
            try:
                cur = c.execute("""
                    INSERT INTO vocab (word, phonetic, pos, definition_en, definition_zh,
                                       example_en, example_zh, theme, difficulty)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (it.get("word"), it.get("phonetic"), it.get("pos"),
                      it.get("definition_en"), it.get("definition_zh"),
                      it.get("example_en"), it.get("example_zh"),
                      it.get("theme"), it.get("difficulty")))
                vid = cur.lastrowid
                # Initial SRS state: due today (local TZ)
                c.execute("""
                    INSERT INTO srs (vocab_id, next_review)
                    VALUES (?, ?)
                """, (vid, today))
                inserted.append(vid)
            except sqlite3.IntegrityError:
                # word already exists, skip
                continue
    return inserted


def get_vocab_by_ids(ids: list[int]) -> list[dict]:
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    with conn() as c:
        rows = c.execute(f"SELECT * FROM vocab WHERE id IN ({placeholders})", ids).fetchall()
    by_id = {r["id"]: dict(r) for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def get_due_review_ids(today: str, limit: int = 10) -> list[int]:
    with conn() as c:
        rows = c.execute("""
            SELECT vocab_id FROM srs
            WHERE next_review <= ?
            ORDER BY next_review ASC, vocab_id ASC
            LIMIT ?
        """, (today, limit)).fetchall()
    return [r["vocab_id"] for r in rows]


# --- daily lesson ---

def get_lesson(d: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM daily_lesson WHERE date = ?", (d,)).fetchone()
    if not row:
        return None
    out = dict(row)
    out["new_vocab_ids"] = json.loads(out["new_vocab_ids"] or "[]")
    out["review_vocab_ids"] = json.loads(out["review_vocab_ids"] or "[]")
    return out


def upsert_lesson(d: str, theme: str, new_ids: list[int], review_ids: list[int]):
    with conn() as c:
        c.execute("""
            INSERT INTO daily_lesson (date, theme, new_vocab_ids, review_vocab_ids)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                theme = excluded.theme,
                new_vocab_ids = excluded.new_vocab_ids,
                review_vocab_ids = excluded.review_vocab_ids
        """, (d, theme, json.dumps(new_ids), json.dumps(review_ids)))


def mark_lesson_complete(d: str):
    with conn() as c:
        c.execute("""
            UPDATE daily_lesson
            SET completed = 1, completed_at = CURRENT_TIMESTAMP
            WHERE date = ?
        """, (d,))


def get_srs_state_for_ids(vocab_ids: list[int]) -> dict:
    """Return dict mapping vocab_id -> dict of srs row, for given IDs."""
    if not vocab_ids:
        return {}
    placeholders = ",".join("?" for _ in vocab_ids)
    with conn() as c:
        rows = c.execute(
            f"SELECT * FROM srs WHERE vocab_id IN ({placeholders})", vocab_ids
        ).fetchall()
    return {r["vocab_id"]: dict(r) for r in rows}


# --- SRS ---

def update_srs(vocab_id: int, ease: float, interval_days: int, next_review: str, correct: bool):
    today = local_time.today_str()
    with conn() as c:
        c.execute("""
            UPDATE srs SET
                ease = ?,
                interval_days = ?,
                next_review = ?,
                reviews_total = reviews_total + 1,
                reviews_correct = reviews_correct + ?,
                last_reviewed = ?,
                status = CASE
                    WHEN interval_days >= 21 THEN 'mature'
                    WHEN reviews_total >= 2 THEN 'review'
                    ELSE 'learning'
                END
            WHERE vocab_id = ?
        """, (ease, interval_days, next_review, 1 if correct else 0, today, vocab_id))


def filter_unreviewed_on(vocab_ids: list[int], date_str: str) -> list[int]:
    """Keep only IDs whose srs.last_reviewed is NOT the given date.
    Preserves input order."""
    if not vocab_ids:
        return []
    placeholders = ",".join("?" for _ in vocab_ids)
    with conn() as c:
        rows = c.execute(
            f"""SELECT vocab_id FROM srs
                WHERE vocab_id IN ({placeholders})
                  AND (last_reviewed IS NULL OR last_reviewed <> ?)""",
            [*vocab_ids, date_str],
        ).fetchall()
    remaining = {r["vocab_id"] for r in rows}
    return [i for i in vocab_ids if i in remaining]


def get_srs(vocab_id: int) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM srs WHERE vocab_id = ?", (vocab_id,)).fetchone()
    return dict(row) if row else None


# --- progress ---

def get_recent_lessons(limit: int = 30) -> list[dict]:
    with conn() as c:
        rows = c.execute("""
            SELECT date, theme, new_vocab_ids, review_vocab_ids, completed
            FROM daily_lesson
            ORDER BY date DESC
            LIMIT ?
        """, (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["new_count"]    = len(json.loads(d["new_vocab_ids"] or "[]"))
        d["review_count"] = len(json.loads(d["review_vocab_ids"] or "[]"))
        d["completed"]    = bool(d["completed"])
        out.append(d)
    return out


def current_streak() -> int:
    """Consecutive days (counting back from today, local TZ) with completed lessons."""
    with conn() as c:
        rows = c.execute("""
            SELECT date FROM daily_lesson
            WHERE completed = 1
            ORDER BY date DESC
        """).fetchall()
    if not rows:
        return 0
    from datetime import date, timedelta
    expected = local_time.today()
    streak = 0
    for r in rows:
        d = date.fromisoformat(r["date"])
        if d == expected:
            streak += 1
            expected = expected - timedelta(days=1)
        elif d == expected + timedelta(days=1):
            # already counted, skip
            continue
        else:
            break
    return streak


# --- chat history ---

def add_chat_message(role: str, content: str | None = None,
                     tool_calls: list | None = None, tool_call_id: str | None = None):
    with conn() as c:
        c.execute(
            "INSERT INTO chat_messages (role, content, tool_calls, tool_call_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (role, content,
             json.dumps(tool_calls) if tool_calls else None,
             tool_call_id, datetime.utcnow().isoformat()),
        )


def get_chat_history(limit: int = 30) -> list[dict]:
    """Return last N messages oldest-first, in OpenAI-compatible format."""
    with conn() as c:
        rows = c.execute(
            "SELECT role, content, tool_calls, tool_call_id FROM chat_messages "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    msgs = []
    for r in reversed(rows):
        m = {"role": r["role"]}
        if r["content"] is not None: m["content"] = r["content"]
        if r["tool_calls"]:        m["tool_calls"] = json.loads(r["tool_calls"])
        if r["tool_call_id"]:      m["tool_call_id"] = r["tool_call_id"]
        msgs.append(m)
    return msgs


def get_chat_history_visible(limit: int = 50) -> list[dict]:
    """For frontend display: only user + assistant content (no raw tool JSON)."""
    with conn() as c:
        rows = c.execute(
            "SELECT role, content FROM chat_messages "
            "WHERE role IN ('user', 'assistant') AND content IS NOT NULL "
            "ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def clear_chat_history():
    with conn() as c:
        c.execute("DELETE FROM chat_messages")


# --- active practice (cloze + mcq, server-side answer storage) ---

def create_active_practice(kind: str, question: str, answer: str,
                           translation: str | None = None,
                           choices: list | None = None,
                           vocab_id: int | None = None) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO active_practice (kind, question, choices, answer, translation, "
            "vocab_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (kind, question,
             json.dumps(choices) if choices else None,
             answer, translation, vocab_id,
             datetime.utcnow().isoformat()),
        )
        return cur.lastrowid


def get_active_practice(practice_id: int) -> dict | None:
    with conn() as c:
        row = c.execute(
            "SELECT * FROM active_practice WHERE id = ?", (practice_id,)
        ).fetchone()
    return dict(row) if row else None


def get_latest_unanswered_practice() -> dict | None:
    with conn() as c:
        row = c.execute(
            "SELECT * FROM active_practice WHERE answered_at IS NULL "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def record_practice_answer(practice_id: int, user_answer: str, was_correct: bool):
    with conn() as c:
        c.execute(
            "UPDATE active_practice SET user_answer = ?, was_correct = ?, "
            "answered_at = ? WHERE id = ?",
            (user_answer, 1 if was_correct else 0,
             datetime.utcnow().isoformat(), practice_id),
        )


def get_progress() -> dict:
    with conn() as c:
        total      = c.execute("SELECT COUNT(*) FROM vocab").fetchone()[0]
        learning   = c.execute("SELECT COUNT(*) FROM srs WHERE status = 'learning'").fetchone()[0]
        reviewing  = c.execute("SELECT COUNT(*) FROM srs WHERE status = 'review'").fetchone()[0]
        mature     = c.execute("SELECT COUNT(*) FROM srs WHERE status = 'mature'").fetchone()[0]
        attempts   = c.execute("SELECT COALESCE(SUM(reviews_total), 0) FROM srs").fetchone()[0]
        correct    = c.execute("SELECT COALESCE(SUM(reviews_correct), 0) FROM srs").fetchone()[0]
        completed_days = c.execute("SELECT COUNT(*) FROM daily_lesson WHERE completed = 1").fetchone()[0]
    accuracy = round(100 * correct / attempts, 1) if attempts else 0.0
    return {
        "total_words":     total,
        "learning":        learning,
        "reviewing":       reviewing,
        "mature":          mature,
        "attempts":        attempts,
        "correct":         correct,
        "accuracy":        accuracy,
        "completed_days":  completed_days,
    }
