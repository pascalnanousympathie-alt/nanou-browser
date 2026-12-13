"""Auth/ledger/transport tests run without optional native render libraries.

Native bytes are independently round-trip tested in test_native_artifacts.
The fixture here explicitly uses a synthetic renderer to isolate the boundary.
"""
from datetime import datetime, timezone
from uuid import uuid4
import pytest

from commercial_store import SandboxLedger, account_id
from public_artifacts import NativeArtifactEngine, TOOLS
from public_jobs import StaticJobManager, TOOLS as JOB_TOOLS
from public_mcp import create_public_mcp_app
from public_runtime import PRINCIPAL, PUBLIC_TOOLS
from public_workspace import SandboxWorkspace, TOOLS as FILE_TOOLS
from tenant_policy import TenantContext, SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, FakePool, keys, verifier, issue, call, rpc
from test_human_console import context, MCP_ORIGIN
from starlette.testclient import TestClient


@pytest.fixture
def env(tmp_path, monkeypatch):
    ledger = SandboxLedger(tmp_path / "native-boundary.sqlite", pro_price_mga=25000)
    workspace = SandboxWorkspace(ledger)
    monkeypatch.setattr("public_artifacts.require_native_dependencies", lambda: None)
    calls = []
    def synthetic(name, payload):
        calls.append((name, payload))
        return b"synthetic-render-boundary"
    monkeypatch.setattr("public_artifacts.render_native", synthetic)
    engine = NativeArtifactEngine(workspace)
    return engine, workspace, calls


def invoke(engine, ctx, name, **args):
    reset = PRINCIPAL.set(ctx)
    try:
        return engine.invoke(name, args)
    finally:
        PRINCIPAL.reset(reset)


def used(engine, ctx):
    return engine.ledger.usage(ctx.account, datetime.now(timezone.utc))["used"]


def test_artifact_gate_and_no_overwrite(env):
    engine, w, calls = env
    a, b = [TenantContext(account_id("https://issuer.example/", str(uuid4()))) for _ in range(2)]
    args = {"path":"demo.docx","title":"Demo","paragraphs":["Synthetic"]}
    assert "error" in engine.invoke("document_create", args)
    assert "error" in invoke(engine,a,"document_create",**args)
    assert not calls
    w.human_grant(a)
    assert "error" in invoke(engine,a,"document_create",**{**args,"path":"../demo.docx"})
    assert "error" in invoke(engine,a,"document_create",**{**args,"path":"demo.pdf"})
    assert "error" in invoke(engine,a,"document_create",**{**args,"paragraphs":["x"*25000]})
    assert "error" in invoke(engine,a,"document_create",**{**args,"paragraphs":["password = 'synthetic-long-test-value'"]})
    assert not calls
    meta = invoke(engine,a,"document_create",**args)
    assert meta["path"] == "demo.docx" and not meta["text"]
    assert w.human_download(a,"demo.docx")[1] == b"synthetic-render-boundary"
    with pytest.raises(ValueError):
        w.human_download(b,"demo.docx")
    assert "error" in invoke(engine,a,"document_create",**args)
    assert len(calls)==1 and used(engine,a)==1
    w.human_revoke(a)
    assert "error" in invoke(engine,a,"document_create",**{**args,"path":"second.docx"})


def test_artifact_quota_and_rollback(env, monkeypatch):
    engine,w,calls=env
    a=TenantContext(account_id("https://issuer.example/",str(uuid4())))
    w.human_grant(a)
    args={"path":"demo.pdf","title":"Demo","paragraphs":["Test"]}
    def failing(*args):
        raise ValueError("synthetic render failure")
    monkeypatch.setattr("public_artifacts.render_native",failing)
    assert "error" in invoke(engine,a,"pdf_create",**args)
    assert used(engine,a)==0 and w.human_list(a)["files"]==[]
    month=datetime.now(timezone.utc).strftime("%Y-%m")
    with engine.ledger._transaction() as db:
        db.execute("INSERT INTO monthly_usage(account_id,month,used) VALUES (?,?,?)",(a.account,month,1000))
    assert "quota" in invoke(engine,a,"pdf_create",**args)["error"].lower()
    assert used(engine,a)==1000 and not calls


def test_native_tools_optional_and_mcp_transport(env, verifier, keys):
    engine,w,calls=env
    a=context("user-a")
    jobs=StaticJobManager(w)
    app,_,_=create_public_mcp_app(verifier,SandboxTenantGate(w.ledger),lambda:FakePool([]),
                                  owner_settings=OWNER_CONFIG,workspace=w,jobs=jobs,artifacts=engine)
    token=issue(keys,"user-a")
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        names={r["name"] for r in rpc(c,token,"tools/list")["result"]["tools"]}
        assert names==PUBLIC_TOOLS|FILE_TOOLS|JOB_TOOLS|TOOLS and len(names)==28
        assert "error" in call(c,token,"pdf_create",path="demo.pdf",title="Demo",paragraphs=["Test"])
        w.human_grant(a)
        for name,args in [
            ("document_create",{"path":"a.docx","title":"Demo","paragraphs":["Test"]}),
            ("spreadsheet_create",{"path":"a.xlsx","title":"Demo","headers":["Value"],"rows":[[42]]}),
            ("presentation_create",{"path":"a.pptx","title":"Demo","slides":[{"title":"Slide","bullets":["Test"]}]}),
            ("pdf_create",{"path":"a.pdf","title":"Demo","paragraphs":["Test"]}),
        ]:
            result=call(c,token,name,**args)
            assert result["path"]==args["path"]
        assert len(calls)==4 and used(engine,a)==4
        assert len(w.human_list(a)["files"])==4
    with pytest.raises(ValueError):
        create_public_mcp_app(verifier,SandboxTenantGate(w.ledger),lambda:FakePool([]),
                              owner_settings=OWNER_CONFIG,artifacts=engine)
