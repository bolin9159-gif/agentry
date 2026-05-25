"""Tool implementations. Each tool returns a JSON-serializable dict/list/str."""
import logging
import os

import gitlab_client
import usage_tracker

log = logging.getLogger("tools")

MONITORED_PROJECT = os.environ.get("GITLAB_MONITORED_PROJECTS", "").split(",")[0].strip()
DIFF_TRUNCATE_CHARS = int(os.environ.get("AGENT_DIFF_TRUNCATE_CHARS", "8000"))
NOTE_BODY_TRUNCATE_CHARS = int(os.environ.get("AGENT_NOTE_BODY_TRUNCATE_CHARS", "1500"))


def _project(project_path: str | None) -> str:
    return (project_path or MONITORED_PROJECT or "").strip()


# ---- Tool functions ----

def list_open_mrs(project_path: str | None = None) -> dict:
    proj = _project(project_path)
    if not proj:
        return {"error": "no project_path provided and no default monitored project"}
    mrs = gitlab_client.list_open_mrs(proj)
    return {
        "project": proj,
        "count": len(mrs),
        "items": [
            {
                "iid": m["iid"],
                "title": m["title"],
                "author": m["author"]["username"] if m.get("author") else None,
                "source_branch": m["source_branch"],
                "target_branch": m["target_branch"],
                "web_url": m.get("web_url"),
                "draft": m.get("draft", False),
            }
            for m in mrs
        ],
    }


def fetch_mr_details(mr_iid: int, project_path: str | None = None) -> dict:
    proj = _project(project_path)
    mr = gitlab_client.get_mr(proj, int(mr_iid))
    return {
        "project": proj,
        "iid": mr["iid"],
        "title": mr["title"],
        "description": (mr.get("description") or "")[:1500],
        "state": mr["state"],
        "draft": mr.get("draft", False),
        "author": mr["author"]["username"] if mr.get("author") else None,
        "source_branch": mr["source_branch"],
        "target_branch": mr["target_branch"],
        "changes_count": mr.get("changes_count"),
        "user_notes_count": mr.get("user_notes_count"),
        "web_url": mr.get("web_url"),
        "sha": mr.get("sha"),
    }


def fetch_mr_diff(mr_iid: int, project_path: str | None = None) -> dict:
    proj = _project(project_path)
    changes = gitlab_client.get_mr_changes(proj, int(mr_iid))
    files: list[dict] = []
    total = 0
    truncated = False
    for c in changes:
        diff = (c.get("diff") or "")
        if "Binary files" in diff:
            files.append({"path": c.get("new_path"), "binary": True, "diff": ""})
            continue
        if total + len(diff) > DIFF_TRUNCATE_CHARS:
            truncated = True
            remain = max(0, DIFF_TRUNCATE_CHARS - total)
            diff = diff[:remain]
        files.append({
            "path": c.get("new_path") or c.get("old_path"),
            "new_file": c.get("new_file", False),
            "deleted": c.get("deleted_file", False),
            "renamed": c.get("renamed_file", False),
            "diff": diff,
        })
        total += len(diff)
        if truncated:
            break
    return {"project": proj, "iid": int(mr_iid), "truncated": truncated, "files": files}


def fetch_mr_comments(mr_iid: int, project_path: str | None = None) -> dict:
    proj = _project(project_path)
    notes = gitlab_client.get_mr_notes(proj, int(mr_iid))
    out = []
    for n in notes:
        if n.get("system"):  # skip system events (assigned, merged, etc.)
            continue
        body = (n.get("body") or "")
        if len(body) > NOTE_BODY_TRUNCATE_CHARS:
            body = body[:NOTE_BODY_TRUNCATE_CHARS] + " …(truncated)"
        out.append({
            "id": n["id"],
            "author": n["author"]["username"] if n.get("author") else None,
            "created_at": n.get("created_at"),
            "body": body,
        })
    return {"project": proj, "iid": int(mr_iid), "count": len(out), "comments": out}


def post_mr_comment(mr_iid: int, body: str, project_path: str | None = None) -> dict:
    """Write action — posts a comment to the MR."""
    proj = _project(project_path)
    body_with_footer = f"{body}\n\n---\n_via mr_agent · LLM tool call_"
    note = gitlab_client.post_mr_note(proj, int(mr_iid), body_with_footer)
    return {
        "project": proj,
        "iid": int(mr_iid),
        "note_id": note.get("id"),
        "ok": True,
        "preview": body[:200],
    }


def get_file_content(file_path: str, ref: str = "main", project_path: str | None = None) -> dict:
    proj = _project(project_path)
    content = gitlab_client.get_file_content(proj, file_path, ref)
    if len(content) > DIFF_TRUNCATE_CHARS:
        return {
            "project": proj, "path": file_path, "ref": ref,
            "truncated": True,
            "content": content[:DIFF_TRUNCATE_CHARS],
            "total_chars": len(content),
        }
    return {"project": proj, "path": file_path, "ref": ref,
            "truncated": False, "content": content}


# ---- get_api_usage ----

def get_api_usage(days: int = 7) -> dict:
    return usage_tracker.stats(days=int(days))


# Dispatcher
REGISTRY = {
    "list_open_mrs":      list_open_mrs,
    "fetch_mr_details":   fetch_mr_details,
    "fetch_mr_diff":      fetch_mr_diff,
    "fetch_mr_comments":  fetch_mr_comments,
    "post_mr_comment":    post_mr_comment,
    "get_file_content":   get_file_content,
    "get_api_usage":      get_api_usage,
}


def execute(name: str, args: dict) -> dict:
    fn = REGISTRY.get(name)
    if not fn:
        return {"error": f"unknown tool: {name}"}
    try:
        return fn(**args)
    except Exception as e:
        log.exception("Tool %s failed: %s", name, e)
        return {"error": f"{type(e).__name__}: {e}"}
