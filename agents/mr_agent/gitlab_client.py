"""GitLab API wrapper. Same shape as mr_reviewer's, plus more endpoints."""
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


def _proj_id(project_path: str) -> str:
    """GitLab accepts URL-encoded project path as ID."""
    return project_path.replace("/", "%2F")


def list_open_mrs(project_path: str) -> list[dict]:
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/merge_requests?state=opened&per_page=20"
    r = httpx.get(url, headers=_headers(), timeout=20)
    r.raise_for_status()
    return r.json()


def get_mr(project_path: str, mr_iid: int) -> dict:
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/merge_requests/{mr_iid}"
    r = httpx.get(url, headers=_headers(), timeout=20)
    r.raise_for_status()
    return r.json()


def get_mr_changes(project_path: str, mr_iid: int) -> list[dict]:
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/merge_requests/{mr_iid}/changes"
    r = httpx.get(url, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json().get("changes", [])


def get_mr_notes(project_path: str, mr_iid: int) -> list[dict]:
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/merge_requests/{mr_iid}/notes?per_page=50"
    r = httpx.get(url, headers=_headers(), timeout=20)
    r.raise_for_status()
    return r.json()


def post_mr_note(project_path: str, mr_iid: int, body: str) -> dict:
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/merge_requests/{mr_iid}/notes"
    r = httpx.post(url, headers=_headers(), json={"body": body}, timeout=20)
    r.raise_for_status()
    return r.json()


def get_file_content(project_path: str, file_path: str, ref: str = "main") -> str:
    enc_file = file_path.replace("/", "%2F")
    url = f"{_base()}/api/v4/projects/{_proj_id(project_path)}/repository/files/{enc_file}/raw?ref={ref}"
    r = httpx.get(url, headers=_headers(), timeout=20)
    r.raise_for_status()
    return r.text
