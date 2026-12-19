from datetime import timedelta
import json

import httpx

from commercial_store import SandboxLedger
from papi_qa import check_forms, ORIGIN, recover_recent, verify_shop
from papi_sandbox_readback import PapiSandboxReadback
from test_commercial_store import A, NOW, TOKEN, create_order, ledger, paid
from test_papi_readback import KEY, fake_client, fixture, respond
from test_papi_recovery_webhook import claimed


def test_shop_proof_requires_signed_history_and_new_provider_read(ledger):
    assert not verify_shop(ledger, lambda _: {})
    order, active = create_order(ledger)
    cb, rb = paid(order, active)
    ledger.settle_verified_sandbox(cb, rb, NOW)
    assert verify_shop(ledger, lambda _: rb)
    for k, v in (("isTestMode", False), ("amount", 0), ("paymentMethod", "BRED"),
                 ("papiPaymentReference", "other"), ("paymentStatus", "PENDING")):
        assert not verify_shop(ledger, lambda _: {**rb, k: v})


def test_no_form_replay_or_url_disclosure(tmp_path, monkeypatch):
    db = SandboxLedger(tmp_path / "probe.db", pro_price_mga=300)
    calls = []
    def handler(request):
        if request.method == "POST":
            q = json.loads(request.content)
            assert q["isTestMode"] is True and q["amount"] == 300
            assert q["notificationUrl"] == ORIGIN + "/sandbox/papi/notify"
            calls.append(q)
            provider = q["provider"]
            path = "card/BRED" if provider == "BRED" else "mobile/" + provider
            data = {"paymentLink": "https://payment-form.papi.mg/NBSBX/payments/a.b.c/" + path,
                    "amount": 300, "paymentReference": q["reference"], "notificationToken": TOKEN,
                    "currency": "MGA", "displayCurrency": "MGA", "notificationUrl": q["notificationUrl"]}
        else:
            data = fixture(calls[-1]["reference"], amount=300, paymentMethod=calls[-1]["provider"])
        return httpx.Response(200, headers={"Content-Type":"application/json"},
                              stream=httpx.ByteStream(json.dumps({"data": data}).encode()))
    fake_client(monkeypatch, handler)
    status = {}
    check_forms(db, KEY, status, NOW)
    assert set(status) == {"BRED", "MVOLA", "AIRTEL_MONEY", "ORANGE_MONEY"}
    assert set(status.values()) == {"bound"}
    check_forms(db, KEY, status, NOW)
    assert len(calls) == 4 and set(status.values()) == {"previously_bound"}


def test_recover_due_once_no_fake_signed_marker(ledger, monkeypatch):
    order, active = claimed(ledger)
    _, rb = paid(order, active)
    fake_client(monkeypatch, respond(rb))
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    assert recover_recent(ledger, reader, NOW)[1] == "idle"
    later = NOW + timedelta(minutes=1)
    assert recover_recent(ledger, reader, later)[1] == "checked"
    assert recover_recent(ledger, reader, later)[1] == "idle"
    assert ledger.usage(A, later)["plan"] == "pro"
    with ledger._transaction() as db:
        assert not db.execute("SELECT 1 FROM sandbox_verified_callbacks").fetchone()
