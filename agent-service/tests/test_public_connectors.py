"""Actual MCP transport for a static local connector registry."""
from uuid import uuid4

from starlette.testclient import TestClient

from commercial_store import SandboxLedger
from public_connectors import TOOLS
from public_jobs import StaticJobManager, TOOLS as JOB_TOOLS
from public_mcp import create_public_mcp_app
from public_runtime import PUBLIC_TOOLS
from public_workspace import SandboxWorkspace, TOOLS as FILE_TOOLS
from tenant_policy import SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, FakePool, keys, verifier, issue, call, rpc, used
from test_human_console import MCP_ORIGIN, context


def test_registered_connector_routes_and_boundaries(tmp_path, verifier, keys):
    ledger = SandboxLedger(tmp_path / "connectors.sqlite", pro_price_mga=25000)
    workspace = SandboxWorkspace(ledger)
    jobs = StaticJobManager(workspace)
    pools = []
    app, _, _ = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), lambda: FakePool(pools),
        owner_settings=OWNER_CONFIG, workspace=workspace, jobs=jobs, connectors=True)
    a, b = issue(keys, "user-a"), issue(keys, "user-b")
    owner = context("user-a")
    file = workspace.human_upload(owner, "demo.txt", b"synthetic note")
    with TestClient(app, base_url=MCP_ORIGIN) as client:
        names = {r["name"] for r in rpc(client,a,"tools/list")["result"]["tools"]}
        assert names == PUBLIC_TOOLS | FILE_TOOLS | JOB_TOOLS | TOOLS
        assert len(names) == 28
        rpc(client, None, "tools/call", {"name":"connector_list","arguments":{}}, status=401)
        listed = call(client,a,"connector_list")["connectors"]
        assert {r["connector"] for r in listed} == {"browser","workspace","jobs"}
        assert all(r["transport"] == "local" and not r["external_connection"] for r in listed)
        assert call(client,a,"connector_status",connector="workspace")["mode"]=="read_only"
        allowed = call(client,a,"connector_tools_list",connector="workspace")["tools"]
        assert {r["name"] for r in allowed} == {"file_list","file_info","file_read","file_search"}

        def via(token, connector, tool, **arguments):
            return call(client,token,"connector_invoke",connector=connector,tool=tool,arguments=arguments)

        assert "error" in via(a,"workspace","file_read",path="demo.txt",offset=0)
        assert used(ledger,"user-a")==0
        workspace.human_grant(owner)
        assert via(a,"workspace","file_read",path="demo.txt",offset=0)["text"]=="synthetic note"
        assert used(ledger,"user-a")==1
        for connector, tool, args in [
            ("https://example.org","file_read",{"path":"demo.txt","offset":0}),
            ("workspace","file_write",{"path":"demo.txt","revision":file["revision"],"text":"changed"}),
            ("workspace","file_read",{"path":"demo.txt","offset":False}),
            ("workspace","file_read",{"path":"demo.txt","offset":0,"owner":"user-b"}),
            ("workspace","file_search",{"query":"x"*5000}),
            ("browser","browser_credential_status",{}),
            ("browser","browser_session_close",{"session_id":str(uuid4())}),
            ("jobs","agent_resume",{"job_id":str(uuid4())}),
            ("jobs","connector_invoke",{}),
        ]:
            assert "error" in via(a,connector,tool,**args)
        assert used(ledger,"user-a")==1
        assert "error" in via(b,"workspace","file_read",path="demo.txt",offset=0)
        workspace.human_grant(context("user-b"))
        assert via(b,"workspace","file_list")["files"]==[]
        assert "error" in via(b,"workspace","file_read",path="demo.txt",offset=0)
        jid=call(client,a,"agent_plan",request_id=str(uuid4()),files=[{"path":file["path"],"revision":file["revision"]}])["job_id"]
        assert via(a,"jobs","agent_progress",job_id=jid)["status"]=="planned"
        assert "error" in via(b,"jobs","agent_progress",job_id=jid)
        sid=call(client,a,"browser_session_create",url="https://example.org/")["session_id"]
        before=used(ledger,"user-a")
        assert via(a,"browser","browser_session_status",session_id=sid)["session_id"]==sid
        assert used(ledger,"user-a")==before
        assert "error" in via(b,"browser","browser_snapshot",session_id=sid)
        assert via(a,"browser","browser_snapshot",session_id=sid)["text"]=="https://example.org/"
        assert used(ledger,"user-a")==before+1
        workspace.human_revoke(owner)
        assert "error" in via(a,"jobs","agent_checkpoint",job_id=jid)
        assert "error" in via(a,"workspace","file_list")
        assert workspace.human_download(owner,"demo.txt")[1]==b"synthetic note"


def test_optional_directory_with_only_browser(tmp_path, verifier, keys):
    ledger=SandboxLedger(tmp_path/"browser-only.sqlite",pro_price_mga=25000)
    app,_,_=create_public_mcp_app(verifier,SandboxTenantGate(ledger),lambda:FakePool([]),
                                 owner_settings=OWNER_CONFIG,connectors=True)
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        token=issue(keys)
        assert {r["connector"] for r in call(c,token,"connector_list")["connectors"]}=={"browser"}
        assert "error" in call(c,token,"connector_tools_list",connector="workspace")
