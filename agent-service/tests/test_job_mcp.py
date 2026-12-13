"""Real FastMCP transport and application-lifetime static scheduler."""
import time
from uuid import uuid4

from starlette.testclient import TestClient

from commercial_store import SandboxLedger
from public_jobs import StaticJobManager, TOOLS as JOB_TOOLS
from public_mcp import create_public_mcp_app
from public_runtime import PUBLIC_TOOLS
from public_workspace import SandboxWorkspace, TOOLS as FILE_TOOLS
from tenant_policy import SandboxTenantGate
from test_public_mcp import CONFIG, OWNER_CONFIG, FakePool, keys, verifier, issue, call, rpc
from test_human_console import context, MCP_ORIGIN


def test_job_tools_and_real_application_worker(tmp_path, verifier, keys):
    ledger = SandboxLedger(tmp_path / "jobs-mcp.sqlite", pro_price_mga=25000)
    w = SandboxWorkspace(ledger)
    manager = StaticJobManager(w)
    a = context("user-a")
    f = w.human_upload(a, "demo.py", b"raise RuntimeError('synthetic, must not execute')")
    app, _, _ = create_public_mcp_app(verifier, SandboxTenantGate(ledger), lambda: FakePool([]),
                                      owner_settings=OWNER_CONFIG, workspace=w, jobs=manager)
    token = issue(keys, "user-a")
    other = issue(keys, "user-b")
    with TestClient(app, base_url=MCP_ORIGIN) as c:
        names = {r["name"] for r in rpc(c, token, "tools/list")["result"]["tools"]}
        assert names == PUBLIC_TOOLS | FILE_TOOLS | JOB_TOOLS and len(names) == 24
        files = [{"path": f["path"], "revision": f["revision"]}]
        assert "error" in call(c, token, "agent_plan", files=files, request_id=str(uuid4()))
        w.human_grant(a)
        job = call(c, token, "agent_plan", files=files, request_id=str(uuid4()))
        jid = job["job_id"]
        assert job["status"] == "planned"
        assert "error" in call(c, other, "agent_resume", job_id=jid)
        assert call(c, token, "agent_resume", job_id=jid)["status"] == "queued"
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            state = call(c, token, "agent_progress", job_id=jid)
            if state["status"] == "completed":
                break
            time.sleep(.15)
        assert state["status"] == "completed", state
        assert call(c, token, "agent_checkpoint", job_id=jid)["results"][0]["ok"]
        assert call(c, token, "agent_history")["jobs"][0]["job_id"] == jid
        report = call(c, token, "artifact_export", job_id=jid, path="reports/demo.md")
        assert report["path"] == "reports/demo.md"
        content = w.human_download(a, "reports/demo.md")[1].decode("utf-8")
        assert "# Nanou static-check report" in content
        assert "Static analysis only" in content
        assert "must not execute" not in content
        assert "error" in call(c, other, "artifact_export", job_id=jid, path="reports/other.md")
        assert call(c, other, "agent_history")["jobs"] == []
        assert "error" in call(c, other, "agent_checkpoint", job_id=jid)
        w.human_revoke(a)
        assert "error" in call(c, token, "agent_checkpoint", job_id=jid)
    # Reopen app, preserve committed history; no automatic code execution.
    fresh = SandboxWorkspace(ledger)
    reopened = StaticJobManager(fresh)
    app2, _, _ = create_public_mcp_app(verifier, SandboxTenantGate(ledger), lambda: FakePool([]),
                                       owner_settings=OWNER_CONFIG, workspace=fresh, jobs=reopened)
    with TestClient(app2, base_url=MCP_ORIGIN) as c:
        assert call(c, token, "agent_progress", job_id=jid)["status"] == "completed"
