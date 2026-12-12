"""Actual ASGI/MCP and multipart transfer tests using synthetic file bytes."""
import os
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from commercial_store import SandboxLedger
from human_console import HumanSessions, compose_sandbox_apps, create_human_console
from profile_consent import ProfileConsentRegistry
from public_mcp import create_public_mcp_app
from public_profile_store import SandboxProfileStore
from public_runtime import PUBLIC_TOOLS
from public_workspace import SandboxWorkspace, TOOLS, MAX_FILE
from tenant_policy import SandboxTenantGate
from test_public_mcp import CONFIG, OWNER_CONFIG, keys, verifier, issue, call, rpc
from test_human_console import MCP_ORIGIN, HUMAN, DEMO, DemoPool, human_login, form_token, field, context


@pytest.fixture
def env(tmp_path, verifier):
    ledger = SandboxLedger(tmp_path / "workspace-http.sqlite", pro_price_mga=25000)
    workspace = SandboxWorkspace(ledger)
    pools = []
    mcp, _, runtime = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), lambda: DemoPool(pools),
        owner_settings=OWNER_CONFIG, workspace=workspace)
    sessions = HumanSessions()
    profiles = SandboxProfileStore(ledger, keys={"test-v1": os.urandom(32)}, active_key="test-v1",
                                    test_origins=frozenset({DEMO}), consent=ProfileConsentRegistry())
    human = create_human_console(runtime, profiles, sessions, console_origin=HUMAN,
                                  demo_origin=DEMO, workspace=workspace)
    app = compose_sandbox_apps(mcp, human, mcp_origin=MCP_ORIGIN, human_origin=HUMAN)
    return SimpleNamespace(app=app, sessions=sessions, workspace=workspace, ledger=ledger)


def page(c):
    return c.get(HUMAN + "/human/files")


def action(c, response, verb, **kwargs):
    return c.post(HUMAN + "/human/files/action", headers={"Origin": HUMAN},
                  data={"csrf": form_token(response), "action": verb, **kwargs})


def upload(c, response, path="notes/demo.txt", data=b"synthetic demo", **changes):
    return c.post(HUMAN + "/human/files/upload", headers={"Origin": HUMAN},
                  data={"csrf": form_token(response), "path": path, "confirm": "yes", **changes},
                  files={"file": ("untrusted-client-name.txt", data, "application/octet-stream")})


def test_actual_transfer_and_all_workspace_tools(env, keys):
    token = issue(keys, "user-a")
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        assert page(c).status_code == 401
        human_login(env, c, "user-a")
        initial = page(c)
        assert "Model access denied by default" in initial.text
        assert "no-store" in initial.headers["cache-control"]
        names = {x["name"] for x in rpc(c, token, "tools/list")["result"]["tools"]}
        assert names == PUBLIC_TOOLS | TOOLS and len(names) == 16
        assert "error" in call(c, token, "file_list")
        uploaded = upload(c, initial)
        assert uploaded.status_code == 200, uploaded.text
        assert "Synthetic file uploaded" in uploaded.text
        assert "untrusted-client-name" not in uploaded.text
        assert "synthetic demo" not in uploaded.text
        assert "error" in call(c, token, "file_read", path="notes/demo.txt")
        granted = action(c, uploaded, "grant", confirm="yes")
        assert granted.status_code == 200 and "grant active" in granted.text
        assert call(c, token, "file_list")["files"][0]["path"] == "notes/demo.txt"
        meta = call(c, token, "file_info", path="notes/demo.txt")
        assert call(c, token, "file_read", path="notes/demo.txt")["text"] == "synthetic demo"
        updated = call(c, token, "file_write", path="notes/demo.txt", revision=meta["revision"], text="new demo")
        new = call(c, token, "file_create", path="source.py", text="print('demo')")
        copied = call(c, token, "file_copy", path="source.py", revision=new["revision"], destination="copy.py")
        moved = call(c, token, "file_move", path="copy.py", revision=copied["revision"], destination="sub/moved.py")
        assert moved["path"] == "sub/moved.py"
        assert len(call(c, token, "file_search", query="demo")["matches"]) == 3
        downloaded = action(c, page(c), "download", path="notes/demo.txt")
        assert downloaded.status_code == 200 and downloaded.content == b"new demo"
        assert downloaded.headers["content-disposition"] == 'attachment; filename="demo.txt"'
        assert downloaded.headers["content-type"] == "application/octet-stream"
        assert downloaded.headers["x-content-type-options"] == "nosniff"
        private = upload(c, page(c), path="demo.pdf", data=b"test binary\x00")
        assert private.status_code == 200
        assert "error" in call(c, token, "file_list")
        denied = action(c, private, "remove", path="notes/demo.txt", revision=meta["revision"], confirm="yes")
        assert denied.status_code == 400
        removed = action(c, page(c), "remove", path="notes/demo.txt", revision=updated["revision"], confirm="yes")
        assert removed.status_code == 200
        assert "<code>notes/demo.txt</code>" not in removed.text
        assert 'name="path" value="notes/demo.txt"' not in removed.text
        assert "notes/demo.txt" not in {r["path"] for r in env.workspace.human_list(context("user-a"))["files"]}
        with pytest.raises(ValueError):
            env.workspace.human_download(context("user-a"), "notes/demo.txt")


def test_upload_auth_csrf_limits_and_cross_tenant(env, keys):
    token = issue(keys, "user-a")
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        assert c.get(HUMAN + "/human/files", headers={"Authorization": "Bearer " + token}).status_code == 401
        assert c.get(MCP_ORIGIN + "/human/files").status_code == 404
        human_login(env, c, "user-a")
        initial = page(c)
        payload = {"csrf": form_token(initial), "path": "x.txt", "confirm": "yes"}
        result = c.post(HUMAN + "/human/files/upload", data=payload, files={"file": ("x.txt", b"test")})
        assert result.status_code == 403
        assert upload(c, initial, path="x.txt", csrf="bad").status_code == 403
        assert upload(c, initial, path="../x.txt").status_code == 400
        assert upload(c, page(c), path="large.pdf", data=b"x" * (MAX_FILE + 1)).status_code == 400
        assert upload(c, page(c), path="x.txt").status_code == 200
        human_login(env, c, "user-b")
        other = page(c)
        assert "x.txt" not in other.text
        assert action(c, other, "download", path="x.txt").status_code == 400
        assert "error" in call(c, issue(keys, "user-b"), "file_list")
        assert env.workspace.human_download(context("user-a"), "x.txt")[1] == b"synthetic demo"
