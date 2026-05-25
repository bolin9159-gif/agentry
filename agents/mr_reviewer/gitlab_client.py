import logging
import os

import httpx

log = logging.getLogger("gitlab")


def _headers() -> dict:
    return {
        "PRIVATE-TOKEN": os.environ["GITLAB_TOKEN"],
        "Accept": "application/json",
    }


def _base() -> str:
    return os.environ.get("GITLAB_BASE_URL", "https://gitlab.com").rstrip("/")


def fetch_mr_diffs(project_id: int, mr_iid: int) -> list[dict]:
    """Return list of changed files for an MR. Each file dict has 'old_path',
    'new_path', 'diff', 'new_file', 'deleted_file', 'renamed_file', etc."""
    url = f"{_base()}/api/v4/projects/{project_id}/merge_requests/{mr_iid}/changes"
    r = httpx.get(url, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json().get("changes", [])


def post_mr_comment(project_id: int, mr_iid: int, body: str) -> dict:
    """Post a regular discussion note to an MR."""
    url = f"{_base()}/api/v4/projects/{project_id}/merge_requests/{mr_iid}/notes"
    r = httpx.post(url, headers=_headers(), json={"body": body}, timeout=30)
    r.raise_for_status()
    return r.json()
