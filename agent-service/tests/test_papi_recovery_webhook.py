import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from papi_sandbox_readback import PapiSandboxReadback
from papi_sandbox_webhook import create_sandbox_webhook
from test_commercial_store import A, B, NOW, QUOTE, SECRET, TOKEN, ledger, paid, signed
from test_papi_readback import KEY, fixture, fake_client, respond


def claimed(ledger, owner=A, key="recover-123"):
    order = ledger.create_intent(owner, key, "MVOLA", NOW)
    ledger.claim_sandbox_checkout(owner, order["reference"], NOW)
    active = fixture(order["reference"], amount=QUOTE)
    ledger.bind_sandbox_readback(owner, order["reference"], active)
    return order, active


def test_authenticated_recovery_is_idempotent_with_later_signed_callback(ledger, monkeypatch):
    order, active = claimed(ledger)
    callback, rb = paid(order, active)
    fake_client(monkeypatch, respond(rb))
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    first = reader.reconcile(ledger, A, order["reference"], NOW)
    second = reader.reconcile(ledger, A, order["reference"], NOW)
    assert first["sandbox"] and first["plan"] == "pro" and not first["duplicate"]
    assert second["duplicate"] and first["pro_until"] == second["pro_until"]
    assert ledger.usage(B, NOW)["plan"] == "free"
    with ledger._transaction() as db:
        assert db.execute("SELECT 1 FROM sandbox_verified_callbacks WHERE reference=?", (order["reference"],)).fetchone() is None
    app = create_sandbox_webhook(ledger, KEY, SECRET, sandbox_shop_verified=True, clock=lambda: NOW)
    raw = json.dumps(callback).encode()
    response = post(app, raw, signed(raw))
    assert response.status_code == 200 and response.json() == {"ok": True}
    assert ledger.usage(A, NOW)["pro_until"] == first["pro_until"]
    assert post(app, raw, signed(raw)).status_code == 200
    with ledger._transaction() as db:
        assert db.execute("SELECT count(*) FROM sandbox_verified_callbacks WHERE reference=?", (order["reference"],)).fetchone()[0] == 1


@pytest.mark.parametrize("field,value", [
    ("isTestMode", False), ("linkStatus", "ACTIVE"), ("paymentStatus", "PENDING"),
    ("paymentStatus", "FAILED"), ("amount", QUOTE + 1), ("currency", "USD"),
    ("paymentMethod", "AIRTEL_MONEY"), ("notificationToken", "wrong-token-123456789"),
    ("papiPaymentReference", None),
])
def test_recovery_rejects_mismatches(ledger, monkeypatch, field, value):
    order, active = claimed(ledger)
    _, rb = paid(order, active)
    fake_client(monkeypatch, respond({**rb, field: value}))
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    with pytest.raises(ValueError):
        reader.reconcile(ledger, A, order["reference"], NOW)
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_recovery_requires_claim_binding_and_owner(ledger, monkeypatch):
    order = ledger.create_intent(A, "recover-123", "MVOLA", NOW)
    active = fixture(order["reference"], amount=QUOTE)
    _, rb = paid(order, active)
    fake_client(monkeypatch, respond(rb))
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    ledger.bind_sandbox_readback(A, order["reference"], active)
    with pytest.raises(ValueError):
        reader.reconcile(ledger, A, order["reference"], NOW)
    order, active = claimed(ledger, key="recover-456")
    _, rb = paid(order, active)
    # Replace mock by a trusted read-back fixture for the new reference.
    with pytest.raises(ValueError):
        ledger._reconcile_authenticated_sandbox(B, order["reference"], rb, NOW)
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_concurrent_authenticated_finalization_once(ledger):
    order, active = claimed(ledger)
    _, rb = paid(order, active)
    def settle(_):
        return ledger._reconcile_authenticated_sandbox(A, order["reference"], rb, NOW)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(settle, range(12)))
    assert sum(not x["duplicate"] for x in results) == 1
    assert len({x["pro_until"] for x in results}) == 1


def post(app, raw, sig, *, path="/sandbox/papi/notify", extra=()):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://sandbox.invalid") as client:
            return await client.post(path, content=raw, headers=[
                ("content-type", "application/json"), ("x-papi-signature", sig), *extra
            ])
    return asyncio.run(send())


def test_signed_http_webhook_requires_signature_before_provider_access(ledger, monkeypatch):
    order, active = claimed(ledger)
    callback, rb = paid(order, active)
    calls = []
    handler = respond(rb)
    def read(request):
        calls.append(request.method)
        return handler(request)
    fake_client(monkeypatch, read)
    app = create_sandbox_webhook(ledger, KEY, SECRET, sandbox_shop_verified=True, clock=lambda: NOW)
    raw = json.dumps(callback).encode()
    assert post(app, raw, "wrong").status_code == 400
    assert post(app, raw + b"x", signed(raw)).status_code == 400
    assert post(app, raw, signed(raw), extra=(("x-papi-signature", signed(raw)),)).status_code == 400
    assert post(app, b"x" * 8193, "wrong").status_code == 413
    assert post(app, raw, signed(raw), path="/wrong").status_code == 404
    assert not calls and ledger.usage(A, NOW)["plan"] == "free"
    assert post(app, raw, signed(raw)).status_code == 200
    assert ledger.usage(A, NOW)["plan"] == "pro"
    assert ledger.usage(B, NOW)["plan"] == "free"
    assert calls == ["GET"]


def test_webhook_refuses_unverified_shop_or_missing_secret(ledger):
    with pytest.raises(ValueError):
        create_sandbox_webhook(ledger, KEY, SECRET)
    with pytest.raises(ValueError):
        create_sandbox_webhook(ledger, KEY, "", sandbox_shop_verified=True)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_readback_not_acknowledged_as_success(ledger, monkeypatch, status):
    order, active = claimed(ledger)
    callback, rb = paid(order, active)
    fake_client(monkeypatch, lambda req: httpx.Response(status, stream=httpx.ByteStream(b"{}")))
    app = create_sandbox_webhook(ledger, KEY, SECRET, sandbox_shop_verified=True, clock=lambda: NOW)
    raw = json.dumps(callback).encode()
    assert post(app, raw, signed(raw)).status_code == 503
    assert ledger.usage(A, NOW)["plan"] == "free"
    with ledger._transaction() as db:
        assert db.execute("SELECT 1 FROM sandbox_verified_callbacks WHERE reference=?", (order["reference"],)).fetchone() is None
