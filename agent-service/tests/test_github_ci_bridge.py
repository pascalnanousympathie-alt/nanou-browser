import json
import httpx
import github_ci_bridge as bridge

RUN = {"id": 101, "name": "Synthetic QA", "head_branch": bridge.BRANCHES[0],
       "head_repository": {"full_name": bridge.REPO}, "head_sha": "a"*40,
       "status": "completed", "conclusion": "success"}

def install(monkeypatch, handler):
    monkeypatch.setenv("NANOU_GITHUB_CI_READ_ENABLED", "true")
    original = httpx.Client
    def factory(**kwargs):
        assert kwargs["verify"] and not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return original(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(httpx, "Client", factory)

def reply(data):
    return httpx.Response(200, json=data)

def test_disabled(monkeypatch):
    monkeypatch.delenv("NANOU_GITHUB_CI_READ_ENABLED", raising=False)
    assert bridge.status()["status"] == "disabled"
    assert "error" in bridge.query("runs", branch=bridge.BRANCHES[0])

def test_public_metadata_and_scope(monkeypatch):
    calls = []
    def handler(request):
        assert request.method == "GET"
        assert request.url.host == "api.github.com"
        assert "authorization" not in request.headers
        calls.append(request.url.path)
        if request.url.path.endswith("/runs"):
            assert request.url.params["branch"] == bridge.BRANCHES[0]
            return reply({"workflow_runs": [RUN, {**RUN, "head_branch": "android-alternative"}]})
        if request.url.path.endswith("/jobs"):
            return reply({"jobs": [{"id": 102, "name": "QA", "status": "completed",
                                    "conclusion": "success", "steps": None, "secret_field": "do not return"}]})
        if request.url.path.endswith("/artifacts"):
            return reply({"artifacts": [{"id": 103, "name": "report", "size_in_bytes": 12,
                                          "expired": False, "archive_download_url": "https://untrusted.invalid"}]})
        return reply(RUN)
    install(monkeypatch, handler)
    assert bridge.status()["status"] == "enabled_unverified"
    assert len(bridge.query("runs", branch=bridge.BRANCHES[0])["runs"]) == 1
    assert bridge.query("run", run_id=101)["run"]["id"] == 101
    jobs = bridge.query("jobs", run_id=101)["jobs"]
    assert jobs[0]["steps"] == [] and "secret_field" not in jobs[0]
    assert "archive_download_url" not in bridge.query("artifacts", run_id=101)["artifacts"][0]
    n = len(calls)
    for op, args in (("runs", {"branch": "../main"}), ("run", {"run_id": True}),
                     ("jobs", {"run_id": -1}), ("dispatch", {"run_id": 101})):
        assert "error" in bridge.query(op, **args)
    assert len(calls) == n

def test_reject_fork_before_jobs(monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.path)
        return reply({**RUN, "head_repository": {"full_name": "other/repo"}})
    install(monkeypatch, handler)
    assert "error" in bridge.query("jobs", run_id=101)
    assert len(calls) == 1

def test_redirect_rate_limit_and_oversize(monkeypatch):
    responses = iter([httpx.Response(302, headers={"Location": "https://untrusted.invalid"}),
                      httpx.Response(403, json={"message": "secret detail"}),
                      httpx.Response(200, content=b"x"*(bridge.MAX_BODY+1),
                                     headers={"Content-Type": "application/json"})])
    install(monkeypatch, lambda request: next(responses))
    for _ in range(3):
        result = bridge.query("run", run_id=101)
        assert "error" in result and "secret detail" not in str(result)

def test_run_id_mismatch(monkeypatch):
    install(monkeypatch, lambda request: reply({**RUN, "id": 999}))
    assert "error" in bridge.query("artifacts", run_id=101)
