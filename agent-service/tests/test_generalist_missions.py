"""Real MCP transport and durable project-neutral mission tests."""
from datetime import datetime, timezone
import os
from uuid import uuid4

import pytest
from starlette.testclient import TestClient
from commercial_store import SandboxLedger
from public_mcp import create_public_mcp_app
from public_workspace import SandboxWorkspace
from public_artifacts import NativeArtifactEngine
from public_runtime import PRINCIPAL
from tenant_policy import SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, FakePool, keys, verifier, issue, call, rpc, used
from test_human_console import MCP_ORIGIN, context
from generalist_missions import TOOLS, MissionEngine


def step(sid,tool,args=None,deps=None,expect=None):
    return {"id":sid,"tool":tool,"arguments":args or {},"depends_on":deps or [],"expect":expect or {}}


def ref(sid,field):
    return {"$ref":sid,"field":field}


def compose(ledger,verifier,monkeypatch):
    workspace=SandboxWorkspace(ledger)
    monkeypatch.setattr("public_artifacts.require_native_dependencies",lambda:None)
    monkeypatch.setattr("public_artifacts.render_native",lambda *a:b"synthetic artifact bytes")
    artifacts=NativeArtifactEngine(workspace)
    pools=[]
    app,_,runtime=create_public_mcp_app(verifier,SandboxTenantGate(ledger),lambda:FakePool(pools),
        owner_settings=OWNER_CONFIG,workspace=workspace,artifacts=artifacts,generalist=True)
    return app,workspace,pools,runtime


def test_project_neutral_cross_domain_execution_and_replay(tmp_path,verifier,keys,monkeypatch):
    ledger=SandboxLedger(tmp_path/"mission.sqlite",pro_price_mga=25000)
    app,w,pools,_=compose(ledger,verifier,monkeypatch)
    a,b=issue(keys,"user-a"),issue(keys,"user-b")
    owner=context("user-a")
    w.human_grant(owner)
    rid=str(uuid4())
    steps=[
        step("open","browser_session_create",{"url":"https://example.org/"}),
        step("inspect","browser_snapshot",{"session_id":ref("open","session_id")},["open"]),
        step("write","file_create",{"path":"reports/note.txt","text":"Synthetic project note"}),
        step("check","file_read",{"path":"reports/note.txt","offset":0},["write"],{"sha256":ref("write","sha256"),"revision":ref("write","revision"),"text_characters":22}),
        step("report","document_create",{"path":"reports/report.docx","title":"Different project","paragraphs":["Synthetic result"]},["check"]),
        step("verify","file_info",{"path":"reports/report.docx"},["report"],{"sha256":ref("report","sha256"),"text":False}),
        step("close","browser_session_close",{"session_id":ref("open","session_id")},["open"],{"closed":True,"ownership_cleanup_pending":False}),
    ]
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        names={t["name"] for t in rpc(c,a,"tools/list")["result"]["tools"]}
        assert TOOLS<=names
        caps=call(c,a,"mission_capabilities")
        assert caps["project_scope"]=="any_authorized_goal"
        assert {"browser","workspace","artifacts"}=={t["group"] for t in caps["tools"]}
        args={"goal":"An unrelated authorized project and its report","request_id":rid,"steps":steps}
        result=call(c,a,"mission_run",**args)
        assert result["status"]=="completed",result
        assert all(r["status"]=="passed" for r in result["steps"])
        assert w.human_download(owner,"reports/note.txt")[1]==b"Synthetic project note"
        assert w.human_download(owner,"reports/report.docx")[1]==b"synthetic artifact bytes"
        assert pools[0].closed
        credits=used(ledger,"user-a")
        assert credits==6
        again=call(c,a,"mission_run",**args)
        assert again["replayed"] and again["status"]=="completed"
        assert used(ledger,"user-a")==credits
        assert "error" in call(c,a,"mission_run",**{**args,"goal":"New different goal"})
        assert "error" in call(c,b,"mission_status",mission_id=rid)
        assert call(c,a,"mission_status",mission_id=rid)["status"]=="completed"
        with ledger._transaction() as db:
            raw=db.execute("SELECT journal FROM sandbox_missions WHERE mission_id=?",(rid,)).fetchone()[0]
        assert "Synthetic project note" not in raw and "https://" not in raw and "reports/" not in raw
    # Restart: status survives, the same action plan is not repeated.
    app2,_,new_pools,_=compose(ledger,verifier,monkeypatch)
    with TestClient(app2,base_url=MCP_ORIGIN) as c:
        assert call(c,a,"mission_run",**args)["replayed"]
        assert not new_pools


def test_full_validation_before_dispatch_and_no_grant_bypass(tmp_path,verifier,keys,monkeypatch):
    ledger=SandboxLedger(tmp_path/"mission-deny.sqlite",pro_price_mga=25000)
    app,w,pools,_=compose(ledger,verifier,monkeypatch)
    a=issue(keys,"user-a")
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        initial=step("open","browser_session_create",{"url":"https://example.org/"})
        for bad in [
            step("bad","terminal_execute",{"command":"echo test"}),
            step("bad","mission_run",{}),
            step("bad","browser_session_close",{"session_id":ref("open","session_id")}),
            step("bad","browser_session_close",{"session_id":str(uuid4()),"owner":"other"}),
            step("bad","file_create",{"path":"x.txt","text":ref("open","session_id")},["open"]),
            step("bad","file_info",{"path":"x.txt"},["later"]),
            step("bad","browser_session_status",{"session_id":False},["open"]),
        ]:
            assert "error" in call(c,a,"mission_run",goal="Safe goal",request_id=str(uuid4()),steps=[initial,bad])
        assert not pools and used(ledger,"user-a")==0
        rid=str(uuid4())
        plan=[step("denied","file_create",{"path":"x.txt","text":"No grant"}),
              step("dependent","file_info",{"path":"x.txt"},["denied"]),
              initial,
              step("close","browser_session_close",{"session_id":ref("open","session_id")},["open"])]
        result=call(c,a,"mission_run",goal="Independent branches",request_id=rid,steps=plan)
        assert result["status"]=="partial"
        assert [s["status"] for s in result["steps"]]==["failed","blocked","passed","passed"]
        assert pools[0].closed
        assert used(ledger,"user-a")==1
        assert w.human_list(context("user-a"))["files"]==[]


def test_postcondition_failure_and_revision_protection(tmp_path,verifier,keys,monkeypatch):
    ledger=SandboxLedger(tmp_path/"mission-check.sqlite",pro_price_mga=25000)
    app,w,_,_=compose(ledger,verifier,monkeypatch)
    owner=context("user-a")
    w.human_grant(owner)
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        a=issue(keys,"user-a")
        result=call(c,a,"mission_run",goal="Verify real output",request_id=str(uuid4()),steps=[
            step("create","file_create",{"path":"a.txt","text":"first"},expect={"size":999}),
            step("bad","file_write",{"path":"a.txt","revision":ref("create","revision"),"text":"second"},["create"]),
            step("other","file_info",{"path":"a.txt"},expect={"size":5}),
        ])
        assert result["status"]=="partial"
        assert [s["status"] for s in result["steps"]]==["failed","blocked","passed"]
        assert result["steps"][0]["reason"]=="postcondition_mismatch"
        assert w.human_download(owner,"a.txt")[1]==b"first"


@pytest.mark.skipif(not os.environ.get("NANOU_TEST_POSTGRES_DSN"),reason="dedicated PostgreSQL CI required")
def test_postgresql_journal_reopen_and_tenant_binding(verifier,keys,monkeypatch):
    from postgres_sandbox import PostgresSandboxLedger
    from psycopg.conninfo import conninfo_to_dict
    dsn=os.environ["NANOU_TEST_POSTGRES_DSN"]
    cfg=conninfo_to_dict(dsn)
    assert cfg["dbname"]=="nanou_browser_sandbox_test"
    assert cfg["host"].startswith(("/tmp/nanou-pg-ci.","/mnt/nanou-pg"))
    ledger=PostgresSandboxLedger(dsn,pro_price_mga=25000)
    app,w,_,_=compose(ledger,verifier,monkeypatch)
    subj="mission-"+uuid4().hex
    owner=context(subj)
    w.human_grant(owner)
    token=issue(keys,subj)
    rid=str(uuid4())
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        args={"goal":"Any authorized report","request_id":rid,"steps":[step("create","file_create",{"path":"test.txt","text":"abc"},expect={"size":3})]}
        assert call(c,token,"mission_run",**args)["status"]=="completed"
    reopened=PostgresSandboxLedger(dsn,pro_price_mga=25000)
    app2,_,_,_=compose(reopened,verifier,monkeypatch)
    with TestClient(app2,base_url=MCP_ORIGIN) as c:
        assert call(c,token,"mission_run",**args)["replayed"]
        assert call(c,token,"mission_status",mission_id=rid)["status"]=="completed"
        assert "error" in call(c,issue(keys,"other-"+uuid4().hex),"mission_status",mission_id=rid)
        assert reopened.usage(owner.account,datetime.now(timezone.utc))["used"]==1
