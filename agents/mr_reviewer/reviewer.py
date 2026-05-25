import logging
import os

import gitlab_client
import prompts
import storage
from llm_client import LLMClient

log = logging.getLogger("reviewer")

MAX_DIFF_CHARS = int(os.environ.get("MR_REVIEW_MAX_DIFF_CHARS", "30000"))


def _format_diff(changes: list[dict]) -> tuple[str, bool]:
    """Concatenate non-binary file diffs. Returns (text, truncated_bool)."""
    parts: list[str] = []
    total = 0
    truncated = False
    for f in changes:
        diff = f.get("diff") or ""
        if not diff or "Binary files" in diff:
            continue
        path = f.get("new_path") or f.get("old_path") or "?"
        chunk = f"\n--- {path} ---\n{diff}"
        if total + len(chunk) > MAX_DIFF_CHARS:
            truncated = True
            break
        parts.append(chunk)
        total += len(chunk)
    return "".join(parts), truncated


def review_mr(project: dict, attrs: dict) -> dict:
    project_id   = project["id"]
    project_path = project.get("path_with_namespace", "?")
    mr_iid       = attrs["iid"]

    log.info("Reviewing %s !%s: %s", project_path, mr_iid, attrs.get("title"))

    changes = gitlab_client.fetch_mr_diffs(project_id, mr_iid)
    if not changes:
        log.info("No changes returned by API")
        return {"posted": False, "reason": "no_changes"}

    diff_text, truncated = _format_diff(changes)
    if not diff_text:
        log.info("Diff empty after filtering")
        return {"posted": False, "reason": "empty_diff"}

    description = (attrs.get("description") or "(無描述)")[:1000]
    user_msg = prompts.REVIEW_USER_TEMPLATE.format(
        title=attrs.get("title", ""),
        description=description,
        source=attrs.get("source_branch", ""),
        target=attrs.get("target_branch", ""),
        diff=diff_text,
        truncated_note="\n\n_diff 過長已截斷_" if truncated else "",
    )

    llm = LLMClient()
    log.info("Calling LLM (diff_chars=%d, truncated=%s)", len(diff_text), truncated)
    review_md = llm.chat(prompts.REVIEW_SYSTEM, user_msg, max_tokens=1500, temperature=0.3)

    body = f"## 🤖 第一輪自動審查\n\n{review_md}"
    if truncated:
        body += f"\n\n_⚠️ 注意：diff 超過 {MAX_DIFF_CHARS} 字元，僅審查前段_"
    body += "\n\n---\n_powered by NemoClaw mr_reviewer · 此為機器初審，最終以人為準_"

    gitlab_client.post_mr_comment(project_id, mr_iid, body)

    last_commit = (attrs.get("last_commit") or {}).get("id") or ""
    storage.mark_reviewed(project_path, mr_iid, last_commit)

    return {
        "posted": True,
        "diff_chars": len(diff_text),
        "truncated": truncated,
        "review_chars": len(review_md),
    }
