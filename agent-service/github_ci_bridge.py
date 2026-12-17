"""Read-only public repository CI metadata. Never executes user code or forwards credentials."""
from __future__ import annotations

import json
import os
import time
from threading import BoundedSemaphore

import httpx

REPO = "pascalnanousympathie-alt/nanou-browser"
API = "https://api.github.com/repos/" + REPO + "/actions"
WEB = "https://github.com/" + REPO + "/actions/runs/"
BRANCHES = ("feat/github-dev-execution", "feat/private-oauth-reconnect")
MAX_BODY = 512 * 1024
_SLOT = BoundedSemaphore(1)


def enabled():
    return os.environ.get("NANOU_GITHUB_CI_READ_ENABLED") == "true"


def status():
    return {"status": "enabled_unverified" if enabled() else "disabled",
            "repository": REPO, "branches": list(BRANCHES),
            "read_only": True, "authenticated": False}


def _id(value):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError("Invalid numeric ID.")
    return value


def _text(value, limit=160):
    return "".join(c for c in value[:limit] if c.isprintable()) if isinstance(value, str) else ""


def _get(client, path, params=None):
    deadline = time.monotonic() + 15
    with client.stream("GET", API + path, params=params) as response:
        if response.status_code != 200:
            raise ValueError("GitHub metadata unavailable.")
        if response.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise ValueError("Unexpected response.")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("Unexpected encoding.")
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            if time.monotonic() > deadline or len(body) + len(chunk) > MAX_BODY:
                raise ValueError("Response exceeded bound.")
            body.extend(chunk)
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError("Unexpected response.")
        return result


def _allowed(run):
    return (isinstance(run, dict) and run.get("head_branch") in BRANCHES
            and isinstance(run.get("head_repository"), dict)
            and run["head_repository"].get("full_name") == REPO)


def _run(run):
    if not _allowed(run):
        raise ValueError("Run outside approved branch or repository.")
    ident = _id(run.get("id"))
    return {"id": ident, "name": _text(run.get("name")),
            "branch": run["head_branch"], "sha": _text(run.get("head_sha"), 64),
            "status": _text(run.get("status")), "conclusion": _text(run.get("conclusion")),
            "created_at": _text(run.get("created_at"), 40), "url": WEB + str(ident)}


def _job(item, run_id):
    ident = _id(item.get("id"))
    steps = item.get("steps") or []
    if not isinstance(steps, list):
        raise ValueError("Invalid job steps.")
    return {"id": ident, "name": _text(item.get("name")),
            "status": _text(item.get("status")), "conclusion": _text(item.get("conclusion")),
            "url": WEB + str(run_id) + "/job/" + str(ident),
            "steps": [{"name": _text(s.get("name")), "status": _text(s.get("status")),
                       "conclusion": _text(s.get("conclusion"))} for s in steps[:30]],
            "steps_truncated": len(steps) > 30}


def _artifact(item, run_id):
    return {"id": _id(item.get("id")), "name": _text(item.get("name")),
            "size_in_bytes": _id(item["size_in_bytes"]) if item.get("size_in_bytes") else 0,
            "expired": item.get("expired") is True,
            "expires_at": _text(item.get("expires_at"), 40),
            "digest": _text(item.get("digest"), 80), "run_url": WEB + str(run_id)}


def query(operation, *, branch=None, run_id=None):
    if not enabled():
        return {"error": "GitHub CI metadata is disabled."}
    try:
        if operation == "runs":
            if branch not in BRANCHES:
                raise ValueError("Branch is not approved.")
        elif operation in ("run", "jobs", "artifacts"):
            _id(run_id)
        else:
            raise ValueError("Invalid operation.")
    except ValueError:
        return {"error": "Invalid or out-of-scope GitHub CI request."}
    if not _SLOT.acquire(blocking=False):
        return {"error": "GitHub CI metadata busy."}
    try:
        with httpx.Client(verify=True, trust_env=False, follow_redirects=False,
                          timeout=httpx.Timeout(10.0, connect=4.0),
                          headers={"Accept": "application/vnd.github+json",
                                   "Accept-Encoding": "identity",
                                   "User-Agent": "Nanou-Browser-CI-Metadata",
                                   "X-GitHub-Api-Version": "2022-11-28"}) as client:
            if operation == "runs":
                data = _get(client, "/runs", {"branch": branch, "per_page": 10})
                items = data["workflow_runs"]
                return {"runs": [_run(r) for r in items[:10] if _allowed(r) and r["head_branch"] == branch],
                        "limited_to": 10, "source": "public GitHub metadata"}
            path = "/runs/" + str(run_id)
            run = _run(_get(client, path))
            if run["id"] != run_id:
                raise ValueError("Run mismatch.")
            if operation == "run":
                return {"run": run}
            data = _get(client, path + "/" + operation, {"per_page": 20})
            items = data[operation]
            fn = _job if operation == "jobs" else _artifact
            return {operation: [fn(item, run_id) for item in items[:20]], "limited_to": 20,
                    "run": run, "source": "public GitHub metadata"}
    except Exception:
        # Never return raw API content, exception, response headers or arbitrary URLs.
        return {"error": "GitHub CI metadata unavailable, rate limited, or outside approved scope."}
    finally:
        _SLOT.release()
