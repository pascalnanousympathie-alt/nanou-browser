import json
from datetime import timedelta

import pytest

from commercial_store import SandboxLedger
from papi_qa import OWNER, BATCH
import papi_direct_qa as qa
from test_commercial_store import NOW, SECRET, TOKEN, signed, paid
from test_papi_readback import fixture, KEY


def prepare(tmp_path, method):
    db = SandboxLedger(tmp_path/"test.db", pro_price_mga=300)
    order = db.create_intent(OWNER, BATCH+"-"+method, method, NOW)
    db.claim_sandbox_checkout(OWNER, order["reference"], NOW)
    active = fixture(order["reference"], amount=300, paymentMethod=method)
    db.bind_sandbox_readback(OWNER, order["reference"], active)
    return db, active


@pytest.mark.parametrize("method", list(qa.TEST_CASES))
def test_direct_qa_exactly_once(tmp_path, monkeypatch, method):
    db, active = prepare(tmp_path, method)
    reader = lambda ref: active
    calls = []
    def server(key, ref, post=None):
        calls.append(post)
        return {"notificationToken": TOKEN, "paymentMethod": method, "papiPaymentReference": "payment-123",
                "paymentStatus": "SUCCESS"}
    monkeypatch.setattr(qa, "call", server)
    ref = qa.initiate(db, reader, KEY, method, NOW)
    assert qa.initiate(db, reader, KEY, method, NOW) == ref
    assert calls == [method] and db.usage(qa.actor(method), NOW)["plan"] == "free"
    raw = json.dumps({**paid({"reference": ref, "provider":method}, active)[0], "amount":300}).encode()
    with pytest.raises(ValueError):
        qa.signed(db, reader, KEY, raw, "", SECRET, NOW)
    assert len(calls) == 1
    assert qa.confirm(db, reader, KEY, ref, NOW) == "SUCCESS"
    with db._transaction() as c:
        assert not c.execute("SELECT 1 FROM sandbox_verified_callbacks").fetchone()
    for i in range(2):
        qa.signed(db, reader, KEY, raw, signed(raw), SECRET, NOW)
    assert db.usage(qa.actor(method), NOW)["pro_until"] == int((NOW+timedelta(days=30)).timestamp())
    assert db.usage(OWNER, NOW)["plan"] == "free"
    with db._transaction() as c:
        assert c.execute("SELECT COUNT(*) FROM sandbox_verified_callbacks").fetchone()[0] == 1


@pytest.mark.parametrize("mode,delay", [(False,0),(True,3600),(None,0)])
def test_direct_refuses_any_unconfirmed_shop(tmp_path,monkeypatch,mode,delay):
    db, active = prepare(tmp_path,"MVOLA")
    monkeypatch.setattr(qa, "call", lambda *args: pytest.fail("no provider initiation"))
    with pytest.raises(ValueError):
        qa.initiate(db,lambda ref:{**active,"isTestMode":mode},KEY,"MVOLA",NOW+timedelta(seconds=delay))
    with db._transaction() as c:
        assert c.execute("SELECT COUNT(*) FROM sandbox_checkout_attempts").fetchone()[0]==1


@pytest.mark.parametrize("field,bad", [("isTestMode",False),("amount",301),("reference","wrong"),
                                       ("notificationUrl","https://wrong.invalid"),("paymentMethod","BRED")])
def test_direct_read_refuses_mismatch(monkeypatch,field,bad):
    from test_papi_readback import REF, fake_client
    import httpx
    data = {"reference":REF,"paymentStatus":"SUCCESS","currency":"MGA","amount":300,
            "paymentMethod":"MVOLA","notificationUrl":qa.CALLBACK,"papiPaymentReference":"payment-123",field:bad}
    def handler(req):
        assert req.method == "GET" and str(req.url) == qa.API+"/"+REF
        return httpx.Response(200,headers={"content-type":"application/json"},
                              stream=httpx.ByteStream(json.dumps({"data":data}).encode()))
    fake_client(monkeypatch,handler)
    with pytest.raises(ValueError):
        qa.call(KEY,REF)


def test_lost_post_reply_uses_only_authenticated_get(tmp_path, monkeypatch):
    db, active = prepare(tmp_path, "ORANGE_MONEY")
    reader = lambda ref: active
    calls = []
    def provider(key, ref, method=None):
        calls.append(method)
        if method:
            raise TimeoutError()
        return {"notificationToken": TOKEN, "paymentMethod": "ORANGE_MONEY",
                "papiPaymentReference": "payment-456", "paymentStatus": "SUCCESS"}
    monkeypatch.setattr(qa, "call", provider)
    with pytest.raises(TimeoutError):
        qa.initiate(db, reader, KEY, "ORANGE_MONEY", NOW)
    ref = qa.initiate(db, reader, KEY, "ORANGE_MONEY", NOW)
    assert qa.confirm(db, reader, KEY, ref, NOW) == "SUCCESS"
    assert calls == ["ORANGE_MONEY", None]
    assert db.usage(qa.actor("ORANGE_MONEY"), NOW)["plan"] == "pro"
