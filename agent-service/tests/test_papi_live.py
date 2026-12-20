"""Local-only provider emulation. The provider test double cannot reach Papi."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from uuid import uuid4

import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict
import pytest
from starlette.testclient import TestClient

import papi_live as live
from tenant_policy import TenantContext


def test_deployment_boundary():
    for val in ("dbname=nanou_browser_sandbox", "dbname=postgres", "dbname=nanou_browser_billing_live"):
        with pytest.raises(ValueError):
            live.validate_dsn(val)
    live.validate_dsn("dbname=nanou_browser_billing_live host=pg.example.org "
                      "user=nanou_billing_runtime sslmode=verify-full channel_binding=require")
    with pytest.raises(ValueError):
        live.Payments(approved=False, amount=999, days=30, dsn="", key="", signing="",
                      contact="help@example.org", origin="https://billing.example.org")


@pytest.fixture
def service(monkeypatch):
    dsn = os.environ.get("NANOU_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("requires disposable PostgreSQL")
    cfg = conninfo_to_dict(dsn)
    assert cfg["dbname"].startswith("nanou_browser_sandbox")
    assert cfg.get("host", "").startswith("/") or cfg.get("host") in ("127.0.0.1", "localhost")
    schema = "t_" + uuid4().hex
    # Isolate this fixture inside the existing CI-only, ephemeral cluster.
    sql = (Path(live.__file__).parent / "live_billing" / "001_billing.sql").read_text()
    role = "rt_" + uuid4().hex
    with psycopg.connect(dsn) as db:
        db.execute("CREATE ROLE " + role + " NOLOGIN")
        db.execute(sql.replace("nanou_billing_runtime", role).replace("nanou_billing", schema))
    real = psycopg.connect

    class Scoped:
        def __enter__(self):
            self.conn = real(dsn, row_factory=live.dict_row)
            self.conn.execute("SET LOCAL ROLE " + role)
            return self

        def __exit__(self, *args):
            return self.conn.__exit__(*args)

        def execute(self, query, params):
            return self.conn.execute(query.replace("nanou_billing", schema), params)

    key = os.urandom(24).hex()
    signing = "pwhsec_" + os.urandom(32).hex()
    origin = "https://orders.example.org"
    payments = live.Payments(dsn="dbname=nanou_browser_billing_live host=pg.example.org "
        "user=nanou_billing_runtime sslmode=verify-full channel_binding=require",
        key=key, signing=signing, origin=origin, amount=1250, days=30,
        contact="help@example.org", approved=True)
    monkeypatch.setattr(payments, "db", Scoped)
    account = [None]
    state = {"test":False, "posts":0, "orders":{}}
    http_client = httpx.Client

    def mock(req):
        assert req.headers["Token"] == key
        if req.method == "POST":
            assert str(req.url) == live.PAPI_LINKS.rstrip("/")
            state["posts"] += 1
            data = json.loads(req.content)
            ref = data["reference"]
            assert not {"isTestMode","paymentTester","testReason"} & data.keys()
            assert data["notificationUrl"] == origin + "/billing/papi/notify"
            created = dict(amount=1250, currency="MGA", displayCurrency="MGA", paymentReference=ref,
                           notificationUrl=data["notificationUrl"], notificationToken=str(uuid4()),
                           paymentLink="https://payment-form.papi.mg/NBSBX/payments/abc.def.ghi")
            state["orders"][ref] = dict(created, merchantPaymentReference=ref,
                linkStatus="ACTIVE", paymentStatus=None, isTestMode=state["test"])
            if state.get("lost"):
                raise httpx.ReadTimeout("test only")
            result = created
        else:
            assert req.method == "GET" and str(req.url).startswith(live.PAPI_LINKS + "NL-")
            result = state["orders"][req.url.path.rsplit("/", 1)[1]]
        return httpx.Response(200, headers={"Content-Type":"application/json"},
            stream=httpx.ByteStream(json.dumps({"data":result}).encode()))

    monkeypatch.setattr(live.httpx, "Client", lambda **kwargs:
        http_client(transport=httpx.MockTransport(mock), **kwargs))

    async def resolve(_):
        return (account[0], "Client") if account[0] else None

    with TestClient(live.billing_app(payments, resolve), base_url=origin) as web:
        def post(action, data, *, signed=False, wrong=False):
            raw = json.dumps(data).encode()
            timestamp = str(int(time.time()))
            headers = {"Content-Type":"application/json", "Origin":origin}
            if signed:
                mac = hmac.new(signing.encode(), timestamp.encode() + b"." + raw, hashlib.sha256)
                headers["X-Papi-Signature"] = "t=" + timestamp + ",v1=" + ("0"*64 if wrong else mac.hexdigest())
            return web.post("/billing/papi/" + action, content=raw, headers=headers)
        yield state, account, post
    with psycopg.connect(dsn) as db:
        db.execute("DROP SCHEMA " + schema + " CASCADE")
        db.execute("DROP ROLE " + role)


def checkout():
    return dict(request=str(uuid4()), confirm=True, amount_mga=1250, days=30)


def test_refuse_sandbox_and_wrong_offer(service):
    state, who, post = service
    order = checkout()
    assert post("checkout",order).status_code == 401
    who[0] = TenantContext("a"*64)
    for values in [dict(confirm=False),dict(amount_mga=300),dict(days=365),dict(account="b"*64)]:
        assert post("checkout",dict(order,**values)).status_code == 400
    assert state["posts"] == 0
    state["test"] = True
    assert post("checkout", order).status_code == 400
    assert post("checkout", order).status_code == 409
    assert state["posts"] == 1
    assert post("account",{}).json()["pro_until"] is None


@pytest.mark.parametrize("method",live.METHODS)
def test_webhook_and_account(service, method):
    state, who, post = service
    a, b = TenantContext("a"*64), TenantContext("b"*64)
    who[0] = a
    order = checkout()
    result = post("checkout", order)
    assert result.status_code == 200
    ref = result.json()["reference"]
    assert post("checkout", order).status_code == 409 and state["posts"] == 1
    record = state["orders"][ref]
    payment = str(uuid4())
    cb = dict(merchantPaymentReference=ref, paymentReference=payment, amount=1250,
              paymentMethod=method, currency="MGA", fee=50, notificationToken=record["notificationToken"],
              paymentStatus="SUCCESS")
    assert post("notify", cb, signed=True, wrong=True).status_code == 400
    assert post("notify", cb, signed=True).status_code == 503
    record.update(paymentMethod=method, paymentStatus="SUCCESS", linkStatus="PAID",
                  papiPaymentReference=payment)
    for values in [dict(amount=1), dict(notificationToken=str(uuid4())),
                   dict(paymentReference=str(uuid4())),dict(isTestMode=True)]:
        assert post("notify",dict(cb, **values), signed=True).status_code == 400
    assert post("account",{}).json()["pro_until"] is None
    who[0] = b
    assert post("verify",dict(reference=ref)).status_code == 400
    assert post("account",{}).json()["orders"] == []
    who[0] = a
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda n: (post("notify",cb,signed=True) if n % 2 else
            post("verify",dict(reference=ref))).status_code,range(4)))
    assert statuses == [200] * 4
    info = post("account",{}).json()
    assert len(info["orders"]) == 1 and info["orders"][0]["paid"]
    assert info["orders"][0]["method"] == method and "notificationToken" not in str(info)
    assert abs(datetime.fromisoformat(info["pro_until"]).timestamp()-time.time()-30*86400)<60
    who[0] = b
    assert post("account",{}).json()["pro_until"] is None


def test_timeout_then_get_only_recovery(service):
    state, who, post = service
    a, b = TenantContext("a"*64), TenantContext("b"*64)
    who[0] = a
    state["lost"] = True
    order = checkout()
    assert post("checkout", order).status_code == 503
    ref = next(iter(state["orders"]))
    assert post("checkout", order).status_code == 409
    who[0] = b
    assert post("verify", dict(reference=ref)).status_code == 400
    who[0] = a
    data = post("verify", dict(reference=ref)).json()
    assert data["status"] == "ready" and data["reference"] == ref
    assert state["posts"] == 1 and post("account", {}).json()["pro_until"] is None


def test_unknown_mode_is_not_live(service):
    state, who, post = service
    who[0] = TenantContext("f"*64)
    state["test"] = None
    assert post("checkout", checkout()).status_code == 400
    ref = next(iter(state["orders"]))
    del state["orders"][ref]["isTestMode"]
    assert post("verify", dict(reference=ref)).status_code == 400
    assert post("account", {}).json()["pro_until"] is None
