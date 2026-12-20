from datetime import timedelta
import os
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.testclient import TestClient

from account_site import website
from account_qa import fixture_purchase, WEB
from commercial_store import account_id
from postgres_sandbox import PostgresSandboxLedger
from public_dashboard import user_dashboard
from sandbox_account import install, request_help, record_test_refund, dashboard, receipt
from tenant_policy import TenantContext, AccessDenied, SandboxTenantGate
from test_commercial_store import A, B, NOW, ledger

a,b = TenantContext(A), TenantContext(B)
HEADERS = {"origin":WEB,"x-nanou-web":"sandbox"}


def test_access_and_actions(ledger):
    install(ledger)
    who = None
    async def resolve(req):
        return who
    with TestClient(website(ledger,resolve,WEB),base_url=WEB) as client:
        def post(action, body):
            return client.post("/api/"+action,json=body,headers=HEADERS)
        assert client.get("/").status_code == post("state",{}).status_code == 401
        who = a
        assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
        assert client.post("/api/state",json={}).status_code == 403
        assert client.post("/api/state",json={},headers={**HEADERS,"origin":"https://other.invalid"}).status_code == 403
        assert post("state",{"account":B}).status_code == 400
        assert post("state",{}).json()["usage"]["plan"]=="free"
        assert post("quote",{"asset":"ETH"}).status_code==400
        assert post("checkout",{"provider":"MVOLA","request":str(uuid4())}).status_code==400
        ref=fixture_purchase(ledger,a,NOW)
        assert post("receipt",{"reference":ref}).json()["fiscal"] is False
        assert post("refund",{"target":ref}).status_code==200
        assert post("erase",{"target":""}).status_code==200
        assert post("state",{}).json()["history"][0]["status"]=="refund_requested"
        who=b
        assert post("receipt",{"reference":ref}).status_code==400
        assert post("refund",{"target":ref}).status_code==400
        assert post("state",{}).json()["history"]==post("state",{}).json()["requests"]==[]
        assert post("verify",{"txid":"0x1","invoice":"other"}).status_code==400


def lifecycle(db,one,two):
    install(db)
    gate=SandboxTenantGate(db)
    assert gate.authorize(one,"browser_session_create",{},NOW)["remaining"]==999
    ref=fixture_purchase(db,one,NOW)
    assert gate.authorize(one,"browser_session_create",{},NOW)["plan"]=="pro"
    assert gate.authorize(two,"browser_session_create",{},NOW)["plan"]=="free"
    assert not dashboard(db,one,NOW)["automatic_debit"]
    with pytest.raises(AccessDenied):
        receipt(db,two,ref)
    second=fixture_purchase(db,one,NOW+timedelta(days=1))
    assert db.usage(one.account,NOW)["pro_until"]==int((NOW+timedelta(days=60)).timestamp())
    request_help(db,one,"refund",second,NOW+timedelta(days=2))
    with db._transaction() as c:
        pay,amount=c.execute("SELECT payment_reference,amount_mga FROM sandbox_orders WHERE reference=?",(second,)).fetchone()
    result={"sandbox":True,"payment":pay,"status":"REFUNDED","amount":amount,"currency":"MGA"}
    at=NOW+timedelta(days=3)
    with pytest.raises(ValueError):
        record_test_refund(db,one,second,dict(result,amount=0),at)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(lambda _:record_test_refund(db,one,second,result,at),range(3)))==1
    assert receipt(db,one,second)["resolved_at"]==int(at.timestamp())
    assert db.usage(one.account,at)["plan"]=="pro"
    assert db.usage(one.account,NOW+timedelta(days=30))["plan"]=="free"
    assert not user_dashboard(db,two,at)["history"]


def test_two_tenants_refund(ledger):
    lifecycle(ledger,a,b)


@pytest.mark.skipif(not os.getenv("NANOU_TEST_POSTGRES_DSN"), reason="isolated postgres required")
def test_pg_portal_reopen():
    dsn=os.environ["NANOU_TEST_POSTGRES_DSN"]
    db=PostgresSandboxLedger(dsn,pro_price_mga=300)
    actors=[TenantContext(account_id("https://site.invalid/",str(uuid4()))) for _ in range(2)]
    lifecycle(db,*actors)
    reopened=PostgresSandboxLedger(dsn,pro_price_mga=300,initialize=False)
    assert len(dashboard(reopened,actors[0],NOW)["history"])==2
    assert not dashboard(reopened,actors[1],NOW)["history"]


@pytest.mark.parametrize("provider",["MVOLA","AIRTEL_MONEY","ORANGE_MONEY","BRED"])
def test_authenticated_web_to_signed_notification_with_stub_provider(ledger,monkeypatch,provider):
    import httpx
    import json
    from papi_qa import ORIGIN
    from papi_sandbox_checkout import PapiSandboxCheckout
    from papi_sandbox_readback import PAPI_LINKS
    from papi_sandbox_webhook import create_sandbox_webhook
    from test_commercial_store import TOKEN, SECRET, QUOTE, paid, signed
    from test_papi_readback import KEY, fake_client, fixture
    from test_papi_recovery_webhook import post

    install(ledger)
    current=a
    async def resolve(request):
        return current
    callback=ORIGIN+"/sandbox/papi/notify"
    checkout=PapiSandboxCheckout(KEY,shop_code="SHOP",sandbox_shop_verified=True,
        notification_url=callback,sandbox_callback_verified=True,stable_callback_origin=ORIGIN)
    site=website(ledger,resolve,WEB,checkout=checkout,hosted_card=True,clock=lambda:NOW)
    webhook=create_sandbox_webhook(ledger,KEY,SECRET,sandbox_shop_verified=True,clock=lambda:NOW)
    attempts=[]
    readback={}
    def provider_response(req):
        if req.method=="POST":
            assert str(req.url)==PAPI_LINKS.rstrip("/")
            order=json.loads(req.content)
            assert order["provider"]==provider and order["amount"]==QUOTE
            assert order["notificationUrl"]==callback and order["isTestMode"] is True
            attempts.append(order["reference"])
            path="card/BRED" if provider=="BRED" else "mobile/"+provider
            data={"amount":QUOTE,"currency":"MGA","displayCurrency":"MGA","notificationToken":TOKEN,
                  "notificationUrl":callback,"paymentReference":attempts[0],
                  "paymentLink":"https://payment-form.papi.mg/SHOP/payments/abc.def.ghi/"+path}
            readback.update(fixture(attempts[0],amount=QUOTE,paymentMethod=provider))
        else:
            assert req.method=="GET" and str(req.url)==PAPI_LINKS+attempts[0]
            data=readback
        return httpx.Response(200,headers={"Content-Type":"application/json"},
                              stream=httpx.ByteStream(json.dumps({"data":data}).encode()))
    with TestClient(site,base_url=WEB) as web:
        fake_client(monkeypatch,provider_response)
        args={"request":str(uuid4()),"provider":provider}
        def send(action,value):
            return web.post("/api/"+action,json=value,headers=HEADERS)
        assert send("checkout",dict(args,amount=1)).status_code==400
        assert send("checkout",args).status_code==200
        assert send("checkout",args).status_code==400 and len(attempts)==1
        assert send("state",{}).json()["usage"]["plan"]=="free"
        payload,completed=paid({"reference":attempts[0],"provider":provider},readback)
        raw=json.dumps(payload).encode()
        assert post(webhook,raw,signed(raw)).status_code==400
        readback.update(completed)
        assert post(webhook,raw,signed(raw)).status_code==200
        assert post(webhook,raw,signed(raw)).status_code==200
        view=send("state",{}).json()
        assert view["usage"]["plan"]=="pro" and len(view["history"])==1
        assert view["usage"]["pro_until"]==int((NOW+timedelta(days=30)).timestamp())
        assert send("receipt",{"reference":attempts[0]}).json()["provider"]==provider
        current=b
        assert send("state",{}).json()["history"]==[]
        assert send("receipt",{"reference":attempts[0]}).status_code==400


@pytest.mark.parametrize("path",["/SHOP/payments/abc.def.ghi/../other", "/SHOP/payments/abc.def.ghi?next=evil",
                                 "/OTHER/payments/abc.def.ghi/card/BRED","/SHOP/payments/abc.def.ghi/%2f"])
def test_bred_hosted_only_rejects_unexpected_redirect(ledger,monkeypatch,path):
    import httpx
    import json
    from papi_qa import ORIGIN
    from papi_sandbox_checkout import PapiSandboxCheckout
    from test_papi_readback import KEY, fake_client
    from test_commercial_store import TOKEN, QUOTE
    url=ORIGIN+"/sandbox/papi/notify"
    checkout=PapiSandboxCheckout(KEY,shop_code="SHOP",sandbox_shop_verified=True,
        notification_url=url,sandbox_callback_verified=True,stable_callback_origin=ORIGIN)
    def reply(req):
        assert req.method=="POST"
        data={"paymentLink":"https://payment-form.papi.mg"+path,"paymentReference":json.loads(req.content)["reference"],
              "currency":"MGA","amount":QUOTE,"displayCurrency":"MGA","notificationUrl":url,"notificationToken":TOKEN}
        return httpx.Response(200,headers={"content-type":"application/json"},
                              stream=httpx.ByteStream(json.dumps({"data":data}).encode()))
    fake_client(monkeypatch,reply)
    with pytest.raises(ValueError):
        checkout.create_hosted_card(ledger,A,str(uuid4()),NOW)
    assert ledger.usage(A,NOW)["plan"]=="free"
