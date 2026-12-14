"""Owner-local, fixed-workflow dispatch. Not imported by the browser service."""
from __future__ import annotations

import argparse
import json
import os
import re
from urllib.parse import quote
import httpx

REPO = "pascalnanousympathie-alt/nanou-browser"
BRANCH = "feat/github-dev-execution"
ROOT = "https://api.github.com/repos/" + REPO
WORKFLOW = "dev-reviewed-dispatch.yml"
WORKFLOW_PATH = "/contents/.github/workflows/" + WORKFLOW
SHA = re.compile(r"[a-f0-9]{40}\Z")
TOKEN = re.compile(r"(?:github_pat_|ghs_)[A-Za-z0-9_]{20,250}\Z")
HEADERS = {"Accept": "application/vnd.github+json", "Accept-Encoding": "identity",
           "User-Agent": "Nanou-Reviewed-Dispatch", "X-GitHub-Api-Version": "2022-11-28"}


def _client():
    return httpx.Client(verify=True, trust_env=False, follow_redirects=False,
                        timeout=httpx.Timeout(10.0, connect=4.0), headers=HEADERS)


def _read(client, path, params=None):
    with client.stream("GET", ROOT + path, params=params) as response:
        if response.status_code == 404:
            return None
        if response.status_code != 200 or response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            if len(body) + len(chunk) > 256 * 1024:
                raise ValueError
            body.extend(chunk)
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError
        return data


def preflight(client, expected_sha):
    if not isinstance(expected_sha, str) or not SHA.fullmatch(expected_sha):
        return "invalid_expected_sha"
    try:
        repo = _read(client, "")
        if not repo or repo.get("full_name") != REPO or repo.get("archived"):
            return "repository_unavailable"
        default = repo.get("default_branch")
        if not isinstance(default, str) or not default or len(default) > 200:
            return "default_branch_unverified"
        branch = _read(client, "/branches/" + quote(BRANCH, safe=""))
        if not branch or branch.get("commit", {}).get("sha") != expected_sha:
            return "candidate_head_mismatch"
        registered = _read(client, WORKFLOW_PATH, {"ref": default})
        if not registered:
            return "workflow_missing_on_default_branch"
        reviewed = _read(client, WORKFLOW_PATH, {"ref": expected_sha})
        if (not reviewed or registered.get("type") != "file" or reviewed.get("type") != "file"
                or not SHA.fullmatch(str(registered.get("sha", "")))
                or registered["sha"] != reviewed.get("sha")):
            return "workflow_blob_mismatch"
        return "ready"
    except Exception:
        return "preflight_unavailable"


def dispatch(expected_sha, *, approved=False):
    if os.environ.get("NANOU_GITHUB_DISPATCH_ENABLED") != "true":
        return {"status": "disabled"}
    if approved is not True:
        return {"status": "owner_approval_required"}
    token = os.environ.get("NANOU_GITHUB_DISPATCH_TOKEN", "")
    if not TOKEN.fullmatch(token):
        return {"status": "dedicated_token_required"}
    with _client() as client:
        state = preflight(client, expected_sha)
        if state != "ready":
            return {"status": state}
        try:
            # A changed ref must fail the workflow's SHA gate before checkout.
            # Never retry a POST automatically; a timeout can mean accepted.
            with client.stream("POST", ROOT + "/actions/workflows/" + WORKFLOW + "/dispatches",
                               headers={"Authorization": "Bearer " + token},
                               json={"ref": BRANCH, "inputs": {"expected_sha": expected_sha}}) as response:
                if response.status_code in (200, 204):
                    return {"status": "accepted_unverified", "sha": expected_sha}
                return {"status": "denied", "http_status": response.status_code}
        except Exception:
            return {"status": "submission_unknown_check_runs_before_retry"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_sha")
    parser.add_argument("--approve-reviewed-commit", action="store_true")
    args = parser.parse_args()
    if args.approve_reviewed_commit:
        result = dispatch(args.expected_sha, approved=True)
    else:
        with _client() as client:
            result = {"status": preflight(client, args.expected_sha)}
    print(json.dumps(result))
    return 0 if result["status"] in ("ready", "accepted_unverified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
