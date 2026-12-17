"""Separate opt-in workflow completion receiver; no execution or deployment."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections import OrderedDict
from threading import Lock
from time import monotonic
from uuid import UUID

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

REPO = "pascalnanousympathie-alt/nanou-browser"
REPO_ID = 1420634159
BRANCHES = {"feat/github-dev-execution", "feat/private-oauth-reconnect"}
MAX_BYTES = 256 * 1024
_SHA = re.compile(r"[a-f0-9]{40}\Z")
_SIG = re.compile(r"sha256=[a-f0-9]{64}\Z")
_LOCK = Lock()
_SEEN = OrderedDict()


def verify(body, signature, secret, event, delivery):
    if not isinstance(body, bytes) or len(body) > MAX_BYTES:
        raise ValueError("invalid body")
    if not isinstance(secret, str) or not 32 <= len(secret) <= 256:
        raise ValueError("invalid configuration")
    if not isinstance(signature, str) or not _SIG.fullmatch(signature):
        raise PermissionError
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise PermissionError
    if event != "workflow_run" or not isinstance(delivery, str) or len(delivery) != 36:
        raise ValueError("invalid event")
    if str(UUID(delivery)) != delivery:
        raise ValueError("invalid delivery")
    payload = json.loads(body)
    run = payload["workflow_run"]
    repo = payload["repository"]
    head_repo = run["head_repository"]
    if (payload["action"] != "completed" or run["status"] != "completed"
            or repo["id"] != REPO_ID or repo["full_name"] != REPO
            or head_repo["id"] != REPO_ID or head_repo["full_name"] != REPO
            or run["head_branch"] not in BRANCHES
            or not isinstance(run["head_sha"], str) or not _SHA.fullmatch(run["head_sha"])):
        raise ValueError("outside scope")
    ident, attempt = run["id"], run["run_attempt"]
    if type(ident) is not int or not 1 <= ident <= 2**63-1 or type(attempt) is not int or not 1 <= attempt <= 1000:
        raise ValueError("invalid run")
    # The delivery header is not signed; deduplicate on signed payload identity.
    return {"run_id": ident, "attempt": attempt, "sha": run["head_sha"]}


def remember(receipt):
    key = (receipt["run_id"], receipt["attempt"])
    now = monotonic()
    with _LOCK:
        while _SEEN and (len(_SEEN) >= 256 or now - next(iter(_SEEN.values())) > 3600):
            _SEEN.popitem(last=False)
        if key in _SEEN:
            return False
        _SEEN[key] = now
        return True


async def receive(request):
    if os.environ.get("NANOU_GITHUB_WEBHOOK_ENABLED") != "true":
        return JSONResponse({"status": "disabled"}, status_code=503)
    secret = os.environ.get("NANOU_GITHUB_WEBHOOK_SECRET", "")
    if not 32 <= len(secret) <= 256:
        return JSONResponse({"status": "configuration_invalid"}, status_code=503)
    if (request.headers.get("content-type", "").split(";")[0].strip() != "application/json"
            or request.headers.get("content-encoding", "identity").lower() != "identity"):
        return JSONResponse({"status": "invalid_content"}, status_code=415)
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BYTES:
                return JSONResponse({"status": "too_large"}, status_code=413)
            body.extend(chunk)
        receipt = verify(bytes(body), request.headers.get("x-hub-signature-256"), secret,
                         request.headers.get("x-github-event"), request.headers.get("x-github-delivery"))
    except PermissionError:
        return JSONResponse({"status": "denied"}, status_code=403)
    except (ValueError, KeyError, TypeError, UnicodeError, AttributeError):
        return JSONResponse({"status": "invalid_event"}, status_code=400)
    fresh = remember(receipt)
    # A hint only. Query authoritative GitHub metadata independently; never trigger work.
    return JSONResponse({"status": "accepted_hint" if fresh else "duplicate",
                         "run_id": receipt["run_id"]}, status_code=202)


app = Starlette(routes=[Route("/github/workflow-run", receive, methods=["POST"])])
