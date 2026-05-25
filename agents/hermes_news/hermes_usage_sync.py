"""R2 workaround: sync Hermes session token counts into shared api_usage.db.

Hermes does not expose a per-LLM-call callback we can hook to write usage
into the cross-agent api_usage.db (the file the 07:05 daily report reads).
But Hermes itself records per-session totals in /root/.hermes/state.db
(sessions table: input_tokens, output_tokens, api_call_count, model).

This sidecar polls state.db every INTERVAL_SEC, computes per-session deltas
since last sync, and inserts matching rows into api_usage.db.api_calls under
agent='hermes_news' so the daily report sees them as if they were logged
inline like the old news_agent did.

Background process, started by entrypoint.sh. If it crashes the container
keeps running — usage sync lagging is non-fatal.
"""
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s usage_sync | %(message)s")
log = logging.getLogger("usage_sync")

STATE_DB     = os.environ.get("HERMES_STATE_DB", "/root/.hermes/state.db")
USAGE_DB     = os.environ.get("USAGE_DB_PATH", "/usage/api_usage.db")
AGENT_NAME   = os.environ.get("AGENT_NAME", "hermes_news")
INTERVAL_SEC = int(os.environ.get("USAGE_SYNC_INTERVAL_SEC", "300"))


@contextmanager
def _ro(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


@contextmanager
def _rw(path):
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_sync_table():
    with _rw(USAGE_DB) as c:
        c.execute("PRAGMA journal_mode = WAL")
        # Track per-session high-water mark so we only insert deltas.
        c.execute("""
            CREATE TABLE IF NOT EXISTS hermes_session_sync (
                session_id          TEXT PRIMARY KEY,
                last_input_tokens   INTEGER DEFAULT 0,
                last_output_tokens  INTEGER DEFAULT 0,
                last_api_call_count INTEGER DEFAULT 0,
                last_synced_at      TEXT
            )
        """)


def _proportional_split(total: int, n: int) -> list[int]:
    """Split `total` into `n` parts, evenly with the remainder on the last row."""
    if n <= 0:
        return []
    base = total // n
    out = [base] * n
    out[-1] += total - base * n
    return out


def sync_once() -> int:
    """Read state.db sessions, write delta rows to api_calls. Returns rows inserted."""
    try:
        with _ro(STATE_DB) as state_c:
            sessions = state_c.execute(
                "SELECT id, model, input_tokens, output_tokens, api_call_count "
                "FROM sessions "
                "WHERE source = 'telegram' AND api_call_count > 0"
            ).fetchall()
    except sqlite3.OperationalError as e:
        # state.db may not exist yet on very first boot
        log.debug("state.db read failed (likely not initialized yet): %s", e)
        return 0

    inserted = 0
    with _rw(USAGE_DB) as usage_c:
        for s in sessions:
            prev = usage_c.execute(
                "SELECT last_input_tokens, last_output_tokens, last_api_call_count "
                "FROM hermes_session_sync WHERE session_id = ?",
                (s["id"],)
            ).fetchone()
            prev_in    = prev["last_input_tokens"]    if prev else 0
            prev_out   = prev["last_output_tokens"]   if prev else 0
            prev_calls = prev["last_api_call_count"]  if prev else 0

            cur_in    = s["input_tokens"]    or 0
            cur_out   = s["output_tokens"]   or 0
            cur_calls = s["api_call_count"]  or 0

            delta_in    = cur_in    - prev_in
            delta_out   = cur_out   - prev_out
            delta_calls = cur_calls - prev_calls

            if delta_calls <= 0:
                continue

            # Split tokens across delta_calls rows so SUM(total_tokens) and COUNT(*)
            # both come out right at report time.
            in_parts  = _proportional_split(max(delta_in,  0), delta_calls)
            out_parts = _proportional_split(max(delta_out, 0), delta_calls)
            now_iso   = datetime.utcnow().isoformat()

            for i in range(delta_calls):
                usage_c.execute(
                    "INSERT INTO api_calls (ts, agent, model, prompt_tokens, "
                    "completion_tokens, total_tokens, duration_ms, succeeded, error) "
                    "VALUES (?, ?, ?, ?, ?, ?, 0, 1, NULL)",
                    (now_iso, AGENT_NAME, s["model"],
                     in_parts[i], out_parts[i], in_parts[i] + out_parts[i]),
                )
                inserted += 1

            usage_c.execute(
                "INSERT INTO hermes_session_sync "
                "(session_id, last_input_tokens, last_output_tokens, "
                "last_api_call_count, last_synced_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "last_input_tokens   = excluded.last_input_tokens, "
                "last_output_tokens  = excluded.last_output_tokens, "
                "last_api_call_count = excluded.last_api_call_count, "
                "last_synced_at      = excluded.last_synced_at",
                (s["id"], cur_in, cur_out, cur_calls, now_iso),
            )

    if inserted:
        log.info("synced %d row(s) across %d session(s)", inserted, len(sessions))
    return inserted


def main():
    log.info("usage_sync starting (state=%s usage=%s interval=%ds)",
             STATE_DB, USAGE_DB, INTERVAL_SEC)
    init_sync_table()
    while True:
        try:
            sync_once()
        except Exception as e:
            log.warning("sync_once crashed: %s", e)
        time.sleep(INTERVAL_SEC)


if __name__ == "__main__":
    main()
