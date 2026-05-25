import logging
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request

import reviewer
import storage
import telegram_sender

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("main")

load_dotenv()
storage.init_db()

app = FastAPI(title="NemoClaw MR Reviewer")


def _monitored_projects() -> list[str]:
    raw = os.environ.get("GITLAB_MONITORED_PROJECTS", "")
    return [p.strip() for p in raw.split(",") if p.strip()]


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    x_gitlab_token: str | None = Header(None, alias="X-Gitlab-Token"),
    x_gitlab_event: str | None = Header(None, alias="X-Gitlab-Event"),
):
    secret = os.environ.get("GITLAB_WEBHOOK_SECRET", "")
    if not secret or x_gitlab_token != secret:
        token_preview = (x_gitlab_token or "")[:8]
        log.warning("Webhook auth failed (header_prefix=%r)", token_preview)
        raise HTTPException(status_code=401, detail="invalid token")

    payload = await request.json()
    if payload.get("object_kind") != "merge_request":
        log.info("Ignoring event: %s / %s", x_gitlab_event, payload.get("object_kind"))
        return {"ok": True, "skipped": "not_mr"}

    attrs        = payload.get("object_attributes", {}) or {}
    project      = payload.get("project", {}) or {}
    project_path = project.get("path_with_namespace", "?")
    mr_iid       = attrs.get("iid")
    action       = attrs.get("action")
    last_commit  = (attrs.get("last_commit") or {}).get("id") or ""

    monitored = _monitored_projects()
    if monitored and project_path not in monitored:
        log.info("Skip non-monitored project: %s", project_path)
        return {"ok": True, "skipped": "not_monitored", "project": project_path}

    if action not in ("open", "reopen", "update"):
        log.info("Skip action: %s on %s!%s", action, project_path, mr_iid)
        return {"ok": True, "skipped": f"action_{action}"}

    if storage.already_reviewed(project_path, mr_iid, last_commit):
        log.info("Skip already-reviewed: %s!%s @ %s",
                 project_path, mr_iid, last_commit[:8])
        return {"ok": True, "skipped": "already_reviewed"}

    log.info("Queue review: %s!%s (%s) by %s", project_path, mr_iid, action, last_commit[:8])
    background.add_task(_review_in_background, project, attrs)
    return {"ok": True, "queued": True, "project": project_path, "mr": mr_iid}


def _review_in_background(project: dict, attrs: dict):
    project_path = project.get("path_with_namespace", "?")
    mr_iid = attrs.get("iid")
    title = attrs.get("title", "")
    mr_url = attrs.get("url", "")
    try:
        result = reviewer.review_mr(project, attrs)
        if result.get("posted"):
            telegram_sender.send(
                f"🤖 MR review posted\n"
                f"{project_path} !{mr_iid}\n"
                f"{title}\n"
                f"{mr_url}"
            )
        else:
            log.info("Review not posted: %s", result.get("reason"))
    except Exception as e:
        log.exception("MR review crashed: %s", e)
        try:
            telegram_sender.send(
                f"⚠️ MR review failed\n"
                f"{project_path} !{mr_iid}\n"
                f"{type(e).__name__}: {str(e)[:200]}"
            )
        except Exception:
            pass


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
