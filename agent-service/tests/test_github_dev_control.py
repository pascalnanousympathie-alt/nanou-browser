import hashlib
import hmac
import json
import httpx
from starlette.testclient import TestClient
import github_dev_dispatch as dispatch
import github_workflow_webhook as webhook

SHA = "a"*40
BLOB = "b"*40
SECRET = "synthetic-test-secret-"+"x"*32
DELIVERY = "12345678-1234-4234-8234-123456789abc"


def fake_client(monkeypatch, missing=False, moved=False, denied=False):
    calls = []
    def handle(request):
        assert request.url.host == "api.github.com"
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            assert request.url.path.endswith("/" + dispatch.WORKFLOW + "/dispatches")
            assert json.loads(request.content) == {"ref": dispatch.BRANCH, "inputs": {"expected_sha": SHA}}
            assert request.headers.get("authorization", "").startswith("Bearer ")
            return httpx.Response(403 if denied else 204)
        assert "authorization" not in request.headers
        if "/branches/" in request.url.path:
            return httpx.Response(200, json={"commit": {"sha": "c"*40 if moved else SHA}})
        if "/contents/" in request.url.path:
            if missing and request.url.params["ref"] == "android-alternative":
                return httpx.Response(404)
            return httpx.Response(200, json={"sha": BLOB, "type": "file"})
        return httpx.Response(200, json={"full_name": dispatch.REPO, "default_branch": "android-alternative"})
    monkeypatch.setattr(dispatch, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handle)))
    return calls


def test_dispatch_disabled_and_owner(monkeypatch):
    monkeypatch.delenv("NANOU_GITHUB_DISPATCH_ENABLED", raising=False)
    assert dispatch.dispatch(SHA)["status"] == "disabled"
    monkeypatch.setenv("NANOU_GITHUB_DISPATCH_ENABLED", "true")
    assert dispatch.dispatch(SHA)["status"] == "owner_approval_required"


def test_dispatch_preflight_and_fixed_post(monkeypatch):
    monkeypatch.setenv("NANOU_GITHUB_DISPATCH_ENABLED", "true")
    monkeypatch.setenv("NANOU_GITHUB_DISPATCH_TOKEN", "github_pat_"+"x"*40)
    calls = fake_client(monkeypatch, missing=True)
    assert dispatch.dispatch(SHA, approved=True)["status"] == "workflow_missing_on_default_branch"
    assert all(method == "GET" for method, _ in calls)
    calls = fake_client(monkeypatch, moved=True)
    assert dispatch.dispatch(SHA, approved=True)["status"] == "candidate_head_mismatch"
    assert all(method == "GET" for method, _ in calls)
    calls = fake_client(monkeypatch)
    assert dispatch.dispatch(SHA, approved=True)["status"] == "accepted_unverified"
    assert sum(method == "POST" for method, _ in calls) == 1
    calls = fake_client(monkeypatch, denied=True)
    assert dispatch.dispatch(SHA, approved=True) == {"status": "denied", "http_status": 403}
    assert sum(method == "POST" for method, _ in calls) == 1


def payload():
    repo = {"id": webhook.REPO_ID, "full_name": webhook.REPO}
    return {"action": "completed", "repository": repo, "workflow_run": {
        "id": 123, "run_attempt": 1, "status": "completed", "head_repository": repo,
        "head_branch": dispatch.BRANCH, "head_sha": SHA}}


def send(client, value, *, signed=True, delivery=DELIVERY):
    body = json.dumps(value).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/github/workflow-run", content=body,
                       headers={"content-type": "application/json", "x-github-event": "workflow_run",
                                "x-github-delivery": delivery,
                                "x-hub-signature-256": signature if signed else "sha256="+"0"*64})


def test_webhook_signature_and_scope(monkeypatch):
    monkeypatch.setenv("NANOU_GITHUB_WEBHOOK_ENABLED", "true")
    monkeypatch.setenv("NANOU_GITHUB_WEBHOOK_SECRET", SECRET)
    webhook._SEEN.clear()
    with TestClient(webhook.app) as client:
        assert send(client, payload(), signed=False).status_code == 403
        invalid = payload()
        invalid["workflow_run"]["head_branch"] = "android-alternative"
        assert send(client, invalid).status_code == 400
        assert send(client, payload()).json()["status"] == "accepted_hint"
        assert send(client, payload(), delivery="22345678-1234-4234-8234-123456789abc").json()["status"] == "duplicate"
        assert client.post("/github/workflow-run", content=b"x"*(webhook.MAX_BYTES+1),
                           headers={"content-type":"application/json"}).status_code == 413
        monkeypatch.delenv("NANOU_GITHUB_WEBHOOK_ENABLED")
        assert send(client, payload()).status_code == 503
