import json
import logging
import os
import re
from datetime import date

import db
import local_time
import prompts
from llm_client import LLMClient

log = logging.getLogger("lesson_gen")


def _start_date() -> date:
    s = os.environ.get("LEARN_START_DATE") or local_time.today_str()
    return date.fromisoformat(s)


def _current_week_index() -> int:
    return max(0, (local_time.today() - _start_date()).days // 7)


def _strip_code_fence(s: str) -> str:
    """Remove ```json ... ``` wrappers some models add."""
    s = s.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)```$", s, re.DOTALL)
    if m:
        return m.group(1).strip()
    return s


def _parse_vocab_json(raw: str) -> list[dict]:
    cleaned = _strip_code_fence(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as e:
        # Try to find the first [ ... ] block
        m = re.search(r"\[.*\]", cleaned, re.DOTALL)
        if not m:
            raise ValueError(f"LLM did not return valid JSON: {e}") from e
        data = json.loads(m.group(0))
    if not isinstance(data, list):
        raise ValueError("LLM JSON is not a list")
    return data


def generate_new_vocab(n: int = 5, max_retries: int = 2) -> list[int]:
    """Generate n new vocab items via LLM and insert into DB. Returns inserted IDs.
    Retries on LLM/network failure with exponential backoff (1s, 2s)."""
    import time

    week = _current_week_index()
    theme_key, theme_zh, level = prompts.theme_for_week(week)
    known = db.get_known_words()
    excluded_str = ", ".join(known[-80:]) if known else "(none)"

    user_msg = prompts.VOCAB_GEN_USER_TEMPLATE.format(
        theme=f"{theme_key} ({theme_zh})",
        level=level,
        n=n,
        excluded=excluded_str,
    )
    llm = LLMClient()
    log.info("Generating %d vocab for theme=%s level=%d", n, theme_key, level)

    raw = None
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            raw = llm.chat(prompts.VOCAB_GEN_SYSTEM, user_msg, max_tokens=1800, temperature=0.7)
            break
        except Exception as e:
            last_err = e
            log.warning("LLM attempt %d/%d failed: %s", attempt + 1, max_retries + 1, e)
            if attempt < max_retries:
                time.sleep(2 ** attempt)
    if raw is None:
        log.error("All %d LLM attempts failed: %s", max_retries + 1, last_err)
        raise RuntimeError(f"LLM unavailable after retries: {last_err}")

    try:
        items = _parse_vocab_json(raw)
    except Exception as e:
        log.error("Parse failed: %s\nRaw: %s", e, raw[:500])
        return []

    for it in items:
        it.setdefault("theme", theme_key)
        it.setdefault("difficulty", level)

    inserted = db.insert_vocab(items)
    log.info("Inserted %d new vocab (LLM returned %d)", len(inserted), len(items))
    return inserted


def get_or_create_today_lesson() -> dict:
    """Idempotent: ensures today's lesson (local TZ) exists with new + review IDs."""
    today = local_time.today_str()
    lesson = db.get_lesson(today)
    if lesson:
        return lesson

    week = _current_week_index()
    theme_key, _, _ = prompts.theme_for_week(week)

    new_ids = generate_new_vocab(n=5)

    # Pick review items (due today, excluding the freshly inserted ones)
    review_candidates = db.get_due_review_ids(today, limit=20)
    review_ids = [i for i in review_candidates if i not in set(new_ids)][:5]

    db.upsert_lesson(today, theme_key, new_ids, review_ids)
    return db.get_lesson(today)


def seed_if_empty():
    """If DB has no vocab, insert seed data so first visit shows something."""
    if db.get_known_words():
        return
    from seed_data import SEED_VOCAB
    n = db.insert_vocab(SEED_VOCAB)
    log.info("Seeded %d initial vocab", len(n))


def backfill_english_definitions():
    """For older rows that lack definition_en, fill from seed data when possible.
    Idempotent — only updates rows where definition_en IS NULL."""
    from seed_data import SEED_VOCAB
    seed_map = {s["word"].lower(): s.get("definition_en") for s in SEED_VOCAB if s.get("definition_en")}
    if not seed_map:
        return
    with db.conn() as c:
        rows = c.execute(
            "SELECT id, word FROM vocab WHERE definition_en IS NULL OR definition_en = ''"
        ).fetchall()
        updated = 0
        for r in rows:
            def_en = seed_map.get(r["word"].lower())
            if def_en:
                c.execute("UPDATE vocab SET definition_en = ? WHERE id = ?", (def_en, r["id"]))
                updated += 1
        if updated:
            log.info("Backfilled definition_en on %d rows", updated)
