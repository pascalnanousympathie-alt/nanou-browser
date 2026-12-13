import asyncio
import hashlib
import hmac
import json
from uuid import uuid4

import httpx
import pytest
from starlette.testclient import TestClient
from cloud_client import CloudSandboxClient, TOOLS
from commercial_store import SandboxLedger
from public_mcp import create_public_mcp_app
from public_runtime import PRINCIPAL, PUBLIC_TOOLS
from tenant_policy import SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, FakePool, keys, verifier, issue, rpc, call
from test_human_console import context, MCP_ORIGIN

KEY = "ab"*32
ORIGIN = "https://cloud-sandbox.example.org"


def test_cloud_mcp_verified_identity_hmac_and_no_owner_fallback(tmp_path,verifier,keys):
    calls=[]
    def handler(r):
        assert str(r.url)==ORIGIN+"/v1/probe"
        assert r.headers["x-nanou-signature"]==hmac.new(bytes.fromhex(KEY),r.content,hashlib.sha256).hexdigest()
        p=json.loads(r.content)
        calls.append(p)
        responses={"ai":{"passed":True,"model":"@cf/meta/llama-3.1-8b-instruct-fast"},
                   "browser":{"passed":True,"fixture":"nanou-cloud-sandbox","png_bytes":100},
                   "workflow":{"accepted":True},"workflow_status":{"status":"complete"}}
        return httpx.Response(200,json={"request_id":p["request_id"],"operation":p["operation"],"result":responses[p["operation"]]})
    bridge=CloudSandboxClient(ORIGIN,KEY,transport=httpx.MockTransport(handler))
    ledger=SandboxLedger(tmp_path/"cloud.sqlite",pro_price_mga=25000)
    app,_,_=create_public_mcp_app(verifier,SandboxTenantGate(ledger),lambda:FakePool([]),owner_settings=OWNER_CONFIG,cloud=bridge)
    assert "error" in asyncio.run(bridge.invoke("cloud_ai_probe",{}))
    with TestClient(app,base_url=MCP_ORIGIN) as c:
        a,b=issue(keys,"user-a"),issue(keys,"user-b")
        assert {x["name"] for x in rpc(c,a,"tools/list")["result"]["tools"]}==PUBLIC_TOOLS|TOOLS
        rpc(c,None,"tools/call",{"name":"cloud_ai_probe","arguments":{}},status=401)
        assert call(c,a,"cloud_ai_probe")["passed"]
        assert call(c,b,"cloud_browser_probe")["png_bytes"]==100
        wf=call(c,a,"cloud_workflow_start")
        assert wf["accepted"] and call(c,a,"cloud_workflow_status",workflow_id=wf["workflow_id"])["status"]=="complete"
        assert "error" in call(c,a,"cloud_workflow_status",workflow_id="not-uuid")
        assert len(calls)==4
        assert calls[0]["account"]==context("user-a").account
        assert calls[1]["account"]==context("user-b").account
        assert calls[3]["target"]==wf["workflow_id"]
        assert all(set(p)=={"account","issued_at","operation","request_id","target"} for p in calls)


@pytest.mark.parametrize("mode",["redirect","quota","oversize","wrong_id","invalid_json","timeout","raw_error"])
def test_failures_no_retry_or_private_details(mode):
    calls=[]
    def provider(r):
        calls.append(r)
        if mode=="redirect":return httpx.Response(302,headers={"Location":"https://elsewhere.example"})
        if mode=="quota":return httpx.Response(429,text="private provider body")
        if mode=="oversize":return httpx.Response(200,headers={"Content-Type":"application/json"},content=b"x"*9000)
        if mode=="wrong_id":return httpx.Response(200,json={"request_id":str(uuid4()),"operation":"ai","result":{"passed":True}})
        if mode=="invalid_json":return httpx.Response(200,headers={"Content-Type":"application/json"},content=b"invalid private text")
        if mode=="timeout":raise httpx.ReadTimeout("private transport detail")
        return httpx.Response(502,text="private provider body")
    bridge=CloudSandboxClient(ORIGIN,KEY,transport=httpx.MockTransport(provider))
    async def exercise():
        token=PRINCIPAL.set(context("user-a"))
        try:return await bridge.invoke("cloud_ai_probe",{})
        finally:PRINCIPAL.reset(token)
    result=asyncio.run(exercise())
    assert "error" in result and "private" not in str(result) and len(calls)==1
    if mode=="quota":assert "quota" in result["error"]


@pytest.mark.parametrize("origin",["http://test.example","https://test.example/path","https://user@test.example","https://test.example:443","https://test.example?x=1"])
def test_fixed_gateway_origin(origin):
    with pytest.raises(ValueError):CloudSandboxClient(origin,KEY)
