"""English-tutor tool implementations for the chat widget."""
import json
import logging
import os
import random
import re
import sqlite3

import db
import local_time
import prompts as lesson_prompts
from llm_client import LLMClient

log = logging.getLogger("chat_tools")


# ====== Vocab selection priority: today > history > random fallback ======

def _today_lesson_ids() -> list[int]:
    today = local_time.today_str()
    with db.conn() as c:
        row = c.execute(
            "SELECT new_vocab_ids, review_vocab_ids FROM daily_lesson WHERE date = ?",
            (today,),
        ).fetchone()
    if not row:
        return []
    out = []
    for k in ("new_vocab_ids", "review_vocab_ids"):
        try:
            out.extend(json.loads(row[k] or "[]"))
        except json.JSONDecodeError:
            pass
    return out


def _historical_lesson_ids() -> set[int]:
    """Every vocab id that has appeared in ANY daily_lesson row."""
    with db.conn() as c:
        rows = c.execute("SELECT new_vocab_ids, review_vocab_ids FROM daily_lesson").fetchall()
    ids: set[int] = set()
    for r in rows:
        for k in ("new_vocab_ids", "review_vocab_ids"):
            try:
                ids.update(json.loads(r[k] or "[]"))
            except json.JSONDecodeError:
                pass
    return ids


def _fetch_vocab_by_ids(ids: list[int], where_extra: str = "") -> list[dict]:
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    sql = f"SELECT * FROM vocab WHERE id IN ({placeholders}) {where_extra} ORDER BY RANDOM()"
    with db.conn() as c:
        rows = c.execute(sql, ids).fetchall()
    return [dict(r) for r in rows]


def _pick_vocab_tiered(num: int, require_example: bool = True) -> tuple[list[dict], dict]:
    """Pick `num` vocab items, prioritising today's lesson, then historical
    lessons, then random fallback. Returns (rows, source_tally) — the tally
    explains how many came from each tier, for logging/debugging."""
    where = "AND example_en IS NOT NULL AND example_en <> ''" if require_example else ""
    today_ids = _today_lesson_ids()
    hist_ids  = _historical_lesson_ids()
    seen_ids  = set(today_ids) | hist_ids

    picked: list[dict] = []
    tally = {"today": 0, "history": 0, "random": 0}

    # Tier 1: today's lesson
    t1 = _fetch_vocab_by_ids(today_ids, where)
    random.shuffle(t1)
    take = t1[: num - len(picked)]
    picked.extend(take); tally["today"] = len(take)

    # Tier 2: historical (excluding today)
    if len(picked) < num:
        hist_only = list(hist_ids - set(today_ids))
        t2 = _fetch_vocab_by_ids(hist_only, where)
        random.shuffle(t2)
        take = t2[: num - len(picked)]
        picked.extend(take); tally["history"] = len(take)

    # Tier 3: anything else
    if len(picked) < num:
        excluded = list(seen_ids)
        with db.conn() as c:
            if excluded:
                ph = ",".join("?" for _ in excluded)
                sql = f"SELECT * FROM vocab WHERE id NOT IN ({ph}) {where} ORDER BY RANDOM() LIMIT ?"
                rows = c.execute(sql, excluded + [num - len(picked)]).fetchall()
            else:
                sql = f"SELECT * FROM vocab WHERE 1=1 {where} ORDER BY RANDOM() LIMIT ?"
                rows = c.execute(sql, (num - len(picked),)).fetchall()
        take = [dict(r) for r in rows]
        picked.extend(take); tally["random"] = len(take)

    return picked, tally


def _strip_code_fence(s: str) -> str:
    s = (s or "").strip()
    m = re.match(r"^```(?:json)?\s*(.*?)```$", s, re.DOTALL)
    return m.group(1).strip() if m else s


def _parse_json_obj(raw: str) -> dict | list:
    cleaned = _strip_code_fence(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # extract first {...} or [...]
        m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if m:
            return json.loads(m.group(0))
        raise


# ---- lookup_word ----

def lookup_word(word: str) -> dict:
    word = (word or "").strip()
    if not word:
        return {"error": "empty word"}

    # Already in vocab?
    with db.conn() as c:
        row = c.execute("SELECT * FROM vocab WHERE LOWER(word) = LOWER(?)", (word,)).fetchone()
        srs_row = None
        if row:
            srs_row = c.execute("SELECT * FROM srs WHERE vocab_id = ?", (row["id"],)).fetchone()
    if row:
        d = dict(row)
        srs_state = dict(srs_row) if srs_row else {}
        return {
            "word": d["word"],
            "phonetic": d["phonetic"],
            "pos": d["pos"],
            "definition_en": d.get("definition_en"),
            "definition_zh": d.get("definition_zh"),
            "example_en": d.get("example_en"),
            "example_zh": d.get("example_zh"),
            "in_my_vocab": True,
            "srs_next_review": srs_state.get("next_review"),
            "srs_reviews_total": srs_state.get("reviews_total"),
        }

    # Not in vocab — ask LLM
    sys = (
        "Look up the given English word. Reply with pure JSON (no markdown fence):\n"
        '{"word":"...","phonetic":"/.../","pos":"n./v./adj.","definition_en":"short","definition_zh":"繁中","example_en":"sentence","example_zh":"中譯"}\n'
        "If the word is misspelled, set definition_en to a correction hint."
    )
    llm = LLMClient()
    raw = llm.chat(sys, f"word: {word}", max_tokens=400, temperature=0.2)
    try:
        data = _parse_json_obj(raw)
    except Exception as e:
        return {"error": f"parse failed: {e}", "raw": raw[:200]}
    if isinstance(data, dict):
        data["in_my_vocab"] = False
    return data


# ---- translate ----

def translate(text: str, target: str = "zh") -> dict:
    text = (text or "").strip()
    if not text:
        return {"error": "empty text"}
    direction = "繁體中文" if target == "zh" else "English"
    sys = (
        f"Translate the user text to {direction}. "
        "Output ONLY the translation. No explanation, no quotes around it."
    )
    llm = LLMClient()
    out = llm.chat(sys, text, max_tokens=400, temperature=0.2)
    return {"original": text, "translation": out, "target": target}


# ---- quiz_me (priority: today's lesson > history > random fallback) ----

def quiz_me(num: int = 3) -> dict:
    num = max(1, min(int(num), 8))
    rows, tally = _pick_vocab_tiered(num, require_example=False)
    if not rows:
        return {"error": "no vocab yet — learn some words first"}

    # Distractor pool: ANY vocab works (distractors don't need to be 'learned')
    with db.conn() as c:
        all_other = [r["word"] for r in c.execute(
            "SELECT word FROM vocab ORDER BY RANDOM() LIMIT 80"
        ).fetchall()]

    items = []
    for r in rows:
        correct = r["word"]
        distractors = [w for w in all_other if w.lower() != correct.lower()]
        random.shuffle(distractors)
        choices = distractors[:3] + [correct]
        random.shuffle(choices)
        prompt = r["definition_zh"] or r["definition_en"] or "(no definition)"
        question = f"哪個字的意思是：{prompt}"
        pid = db.create_active_practice(
            kind="mcq", question=question, answer=correct,
            choices=choices, vocab_id=r["id"],
        )
        items.append({"id": pid, "question": question, "choices": choices})
    log.info("quiz_me picked %d items from tiers: %s", len(rows), tally)
    return {
        "kind": "mcq",
        "num": len(items),
        "items": items,
        "source_tally": tally,        # for logging / future UI hint
        "instruction_for_agent": (
            "Display each English 'word' in 'choices' VERBATIM — do NOT translate the choice "
            "words. The 'question' is already in Chinese (definition) so that part is fine. "
            "DO NOT mark any choice as correct. Wait for user to pick. "
            "When they answer, call submit_answer."
        ),
    }


# ---- practice_cloze (priority: today > history > random; answer hidden) ----

def practice_cloze(num: int = 2) -> dict:
    num = max(1, min(int(num), 5))
    rows, tally = _pick_vocab_tiered(num, require_example=True)
    if not rows:
        return {"error": "no vocab with example sentences yet"}
    items = []
    for r in rows:
        word = r["word"]
        sent = r["example_en"] or ""
        pat = re.compile(re.escape(word), re.IGNORECASE)
        blanked = pat.sub("_____", sent, count=1)
        pid = db.create_active_practice(
            kind="cloze", question=blanked, answer=word,
            translation=r["example_zh"], vocab_id=r["id"],
        )
        items.append({"id": pid, "question": blanked})
    log.info("practice_cloze picked %d items from tiers: %s", len(rows), tally)
    return {
        "kind": "cloze",
        "num": len(items),
        "items": items,
        "source_tally": tally,
        "instruction_for_agent": (
            "Display each 'question' string VERBATIM in English — do NOT translate "
            "the English sentences into Chinese. The user is here to practise English, "
            "so the question MUST stay English. You may wrap with Chinese explanation "
            "around it, but the English sentence itself must be untouched. "
            "Then wait for user to attempt; call submit_answer when they reply with a guess."
        ),
    }


# ---- submit_answer / reveal_answer / practice_translation ----

def submit_answer(answer: str, practice_id: int | None = None) -> dict:
    """User submits a guess; we look up the active practice and check."""
    if practice_id is not None:
        p = db.get_active_practice(int(practice_id))
    else:
        p = db.get_latest_unanswered_practice()
    if not p:
        return {"error": "no active practice — ask the user to run quiz_me or practice_cloze first"}

    user_ans = (answer or "").strip().lower()
    correct  = (p["answer"] or "").strip().lower()
    is_correct = user_ans == correct

    db.record_practice_answer(p["id"], answer, is_correct)

    return {
        "practice_id": p["id"],
        "kind":        p["kind"],
        "question":    p["question"],
        "user_answer": answer,
        "correct":     is_correct,
        # Correct answer is NOT included — only revealed via reveal_answer
    }


def reveal_answer(practice_id: int | None = None) -> dict:
    """User explicitly gives up — return the correct answer."""
    if practice_id is not None:
        p = db.get_active_practice(int(practice_id))
    else:
        p = db.get_latest_unanswered_practice()
    if not p:
        # Fall back: last EVER practice (even if already answered)
        with db.conn() as c:
            row = c.execute(
                "SELECT * FROM active_practice ORDER BY id DESC LIMIT 1"
            ).fetchone()
        p = dict(row) if row else None
    if not p:
        return {"error": "no practice to reveal"}
    return {
        "practice_id": p["id"],
        "question":    p["question"],
        "answer":      p["answer"],
    }


def practice_translation(practice_id: int | None = None) -> dict:
    """User asks for Chinese translation of the practice sentence."""
    if practice_id is not None:
        p = db.get_active_practice(int(practice_id))
    else:
        p = db.get_latest_unanswered_practice()
    if not p:
        with db.conn() as c:
            row = c.execute(
                "SELECT * FROM active_practice ORDER BY id DESC LIMIT 1"
            ).fetchone()
        p = dict(row) if row else None
    if not p:
        return {"error": "no practice to translate"}
    return {
        "practice_id": p["id"],
        "question":    p["question"],
        "translation": p.get("translation") or "(no stored translation for this item)",
    }


# ---- explain_grammar ----

def explain_grammar(sentence: str) -> dict:
    sentence = (sentence or "").strip()
    if not sentence:
        return {"error": "empty sentence"}
    sys = (
        "你是英文文法老師。對使用者給的英文句子：\n"
        "1. 指出文法錯誤（若有），引用具體位置\n"
        "2. 給出正確版本（若有錯）\n"
        "3. 簡述涉及的文法點（一兩行）\n"
        "用繁體中文，直接給結論不要前言"
    )
    llm = LLMClient()
    out = llm.chat(sys, sentence, max_tokens=600, temperature=0.2)
    return {"sentence": sentence, "analysis": out}


# ---- my_progress ----

def my_progress() -> dict:
    progress = db.get_progress()
    progress["streak_days"] = db.current_streak()
    # add current theme
    try:
        import lesson_generator
        wk = lesson_generator._current_week_index()
        key, zh, level = lesson_prompts.theme_for_week(wk)
        progress["current_theme"] = key
        progress["target_level"]  = level
        progress["week_index"]    = wk
    except Exception as e:
        progress["theme_error"]   = str(e)
    return progress


# ---- add_to_vocab ----

def add_to_vocab(word: str, definition_zh: str = "", example_en: str = "") -> dict:
    word = (word or "").strip()
    if not word:
        return {"error": "empty word"}
    # If definition or example missing, ask LLM to fill in
    if not definition_zh or not example_en:
        sys = (
            "Generate vocab entry as pure JSON:\n"
            '{"word":"...","phonetic":"/.../","pos":"...","definition_en":"...","definition_zh":"繁中","example_en":"...","example_zh":"中譯","difficulty":500}'
        )
        try:
            llm = LLMClient()
            raw = llm.chat(sys, f"word: {word}", max_tokens=400, temperature=0.2)
            data = _parse_json_obj(raw)
        except Exception as e:
            return {"error": f"LLM lookup failed: {e}"}
        if not isinstance(data, dict):
            return {"error": "LLM did not return object"}
        # user-provided overrides if any
        if definition_zh: data["definition_zh"] = definition_zh
        if example_en:    data["example_en"]    = example_en
        data["theme"] = "user_added"
    else:
        data = {
            "word": word, "phonetic": "", "pos": "n.",
            "definition_en": "", "definition_zh": definition_zh,
            "example_en": example_en, "example_zh": "",
            "theme": "user_added", "difficulty": 500,
        }

    inserted = db.insert_vocab([data])
    if inserted:
        return {"added": True, "id": inserted[0], "word": data["word"]}
    return {"added": False, "reason": "word already in vocab"}


# ---- Dispatcher ----

REGISTRY = {
    "lookup_word":          lookup_word,
    "translate":            translate,
    "quiz_me":              quiz_me,
    "practice_cloze":       practice_cloze,
    "submit_answer":        submit_answer,
    "reveal_answer":        reveal_answer,
    "practice_translation": practice_translation,
    "explain_grammar":      explain_grammar,
    "my_progress":          my_progress,
    "add_to_vocab":         add_to_vocab,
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
