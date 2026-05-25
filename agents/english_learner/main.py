import logging
import os

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import chat_agent
import db
import lesson_generator
import local_time
import prompts
import srs
import telegram_sender

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("main")

load_dotenv()
db.init_db()
lesson_generator.seed_if_empty()
lesson_generator.backfill_english_definitions()

app = FastAPI(title="NemoClaw Learn")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    today_str = local_time.today_str()
    lesson = lesson_generator.get_or_create_today_lesson()

    # Hide cards already answered today (their last_reviewed = today_str)
    remaining_new = db.filter_unreviewed_on(lesson["new_vocab_ids"], today_str)
    remaining_review = db.filter_unreviewed_on(lesson["review_vocab_ids"], today_str)

    new_items    = db.get_vocab_by_ids(remaining_new)
    review_items = db.get_vocab_by_ids(remaining_review)

    total_today = len(lesson["new_vocab_ids"]) + len(lesson["review_vocab_ids"])
    done_today  = total_today - len(new_items) - len(review_items)

    week = lesson_generator._current_week_index()
    theme_key, theme_zh, level = prompts.theme_for_week(week)

    progress = db.get_progress()
    return templates.TemplateResponse(
        "today.html",
        {
            "request": request,
            "page": "today",
            "today": today_str,
            "theme_key": theme_key,
            "theme_zh": theme_zh,
            "level": level,
            "new_items": new_items,
            "review_items": review_items,
            "lesson_completed": bool(lesson["completed"]),
            "progress": progress,
            "done_today": done_today,
            "total_today": total_today,
        },
    )


@app.get("/history", response_class=HTMLResponse)
def history(request: Request):
    lessons = db.get_recent_lessons(30)
    streak  = db.current_streak()
    progress = db.get_progress()
    week = lesson_generator._current_week_index()
    theme_key, _, _ = prompts.theme_for_week(week)
    return templates.TemplateResponse(
        "history.html",
        {
            "request": request,
            "page": "history",
            "lessons": lessons,
            "streak": streak,
            "progress": progress,
            "theme_key": theme_key,
        },
    )


@app.get("/history/{date_str}", response_class=HTMLResponse)
def history_detail(request: Request, date_str: str):
    lesson = db.get_lesson(date_str)
    if not lesson:
        return RedirectResponse(url="/history", status_code=303)

    new_items    = db.get_vocab_by_ids(lesson["new_vocab_ids"])
    review_items = db.get_vocab_by_ids(lesson["review_vocab_ids"])

    # Annotate each vocab with its current SRS state (so user sees mastery)
    all_ids = lesson["new_vocab_ids"] + lesson["review_vocab_ids"]
    srs_map = db.get_srs_state_for_ids(all_ids)

    def annotate(items):
        for v in items:
            s = srs_map.get(v["id"]) or {}
            v["srs_reviews"]  = s.get("reviews_total", 0)
            v["srs_correct"]  = s.get("reviews_correct", 0)
            v["srs_status"]   = s.get("status", "learning")
            v["srs_last_reviewed"] = s.get("last_reviewed")
        return items

    new_items    = annotate(new_items)
    review_items = annotate(review_items)

    week = lesson_generator._current_week_index()
    theme_key, _, _ = prompts.theme_for_week(week)

    return templates.TemplateResponse(
        "history_detail.html",
        {
            "request": request,
            "page": "history",
            "lesson": lesson,
            "new_items": new_items,
            "review_items": review_items,
            "theme_key": theme_key,
        },
    )


@app.post("/api/answer")
def api_answer(vocab_id: int = Form(...), correct: str = Form(...)):
    is_correct = correct.lower() in ("true", "1", "yes")
    state = db.get_srs(vocab_id)
    if not state:
        return JSONResponse({"error": "vocab not found"}, status_code=404)
    new_ease, new_interval, next_review = srs.next_schedule(
        state["ease"], state["interval_days"], is_correct
    )
    db.update_srs(vocab_id, new_ease, new_interval, next_review, is_correct)
    log.info("Answer: vocab_id=%s correct=%s -> next in %d days",
             vocab_id, is_correct, new_interval)
    return JSONResponse({"ok": True, "next_in_days": new_interval})


@app.post("/api/complete")
def api_complete():
    db.mark_lesson_complete(local_time.today_str())
    return RedirectResponse(url="/", status_code=303)


# ---- Chat widget endpoints ----

@app.get("/api/chat/history")
def api_chat_history():
    return {"messages": db.get_chat_history_visible(limit=80)}


@app.post("/api/chat")
async def api_chat(request: Request):
    body = await request.json()
    message = (body.get("message") or "").strip()
    if not message:
        return JSONResponse({"error": "empty message"}, status_code=400)
    try:
        result = chat_agent.run(message)
        return {"reply": result["reply"], "iterations": result.get("iterations", 0)}
    except Exception as e:
        log.exception("chat_agent crashed: %s", e)
        return JSONResponse(
            {"reply": f"⚠️ Tutor 出問題了：{type(e).__name__}: {e}"},
            status_code=500,
        )


@app.post("/api/chat/clear")
def api_chat_clear():
    db.clear_chat_history()
    return {"ok": True}


# ---- Scheduler ----

def _scheduled_generate():
    log.info("Scheduled daily lesson generation...")
    try:
        lesson = lesson_generator.get_or_create_today_lesson()
        new_count = len(lesson.get("new_vocab_ids", []))
        review_count = len(lesson.get("review_vocab_ids", []))
        week = lesson_generator._current_week_index()
        _, theme_zh, level = prompts.theme_for_week(week)
        msg = (
            f"🎓 今日英文課程已就緒\n"
            f"主題：{theme_zh}\n"
            f"目標 TOEIC {level}\n"
            f"新詞 {new_count} 個 · 複習 {review_count} 個\n"
            f"https://learn.example.com/"
        )
        telegram_sender.send(msg)
    except Exception as e:
        log.exception("Scheduled generation failed: %s", e)
        # Still notify so user knows cron fired but generation broke
        try:
            telegram_sender.send(
                f"⚠️ 今日英文課程生成失敗\n"
                f"原因：{type(e).__name__}: {str(e)[:200]}\n"
                f"請開 https://learn.example.com/ 觸發重試"
            )
        except Exception:
            pass


def _start_scheduler():
    cron_expr = os.environ.get("LEARN_SCHEDULE_CRON", "0 5 * * *")
    tz = os.environ.get("TZ", "UTC")
    sched = BackgroundScheduler(timezone=tz)
    sched.add_job(_scheduled_generate, CronTrigger.from_crontab(cron_expr, timezone=tz),
                  id="daily_lesson", max_instances=1, coalesce=True)
    sched.start()
    log.info("Scheduler started: cron='%s' tz=%s", cron_expr, tz)


_start_scheduler()


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
