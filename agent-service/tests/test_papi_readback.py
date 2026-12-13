"""Wire-contract regressions, using a fake HTTP transport and synthetic credentials."""
from datetime import datetime, timezone
import hashlib
import hmac
import json

import httpx
import pytest

from papi_sandbox_readback import PapiSandboxReadback, PAPI_LINKS
from papi_sandbox_signature import process_signed_callback, verify_signature
from test_commercial_store import A, B, NOW, QUOTE, SECRET, TOKEN, ledger, paid, signed

REF = "NB-11111111-2222-4333-8444-555555555555"
KEY = "synthetic-api-key"


def fixture(reference=REF, **overrides):
    return {"isTestMode": True, "merchantPaymentReference": reference,
            "amount": 25000.0, "currency": "MGA", "paymentMethod": "MVOLA",
            "linkStatus": "ACTIVE", "paymentStatus": None, "papiPaymentReference": None,
            "notificationToken": TOKEN, "payerEmail": "synthetic@example.org", **overrides}


def fake_client(monkeypatch, handler):
    original = httpx.Client
    def client(**kwargs):
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        return original(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr("papi_sandbox_readback.httpx.Client", client)


def respond(data):
    def handler(request):
        assert request.method == "GET" and str(request.url) == PAPI_LINKS + data["merchantPaymentReference"]
        assert request.headers["Token"] == KEY
        return httpx.Response(200, headers={"content-type": "application/json"},
                              stream=httpx.ByteStream(json.dumps({"data": data}).encode()))
    return handler


def test_dedicated_shop_and_fixed_readback(monkeypatch):
    with pytest.raises(ValueError):
        PapiSandboxReadback(KEY)
    fake_client(monkeypatch, respond(fixture()))
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    data = reader(REF)
    assert data["amount"] == QUOTE and type(data["amount"]) is int
    assert "payerEmail" not in data
    for value in ("https://evil.example", "../other", "ORDER-123"):
        with pytest.raises(ValueError):
            reader(value)


@pytest.mark.parametrize("overrides", [
    {"isTestMode": False}, {"isTestMode": 1}, {"currency": "USD"},
    {"amount": 25000.5}, {"amount": "25000"}, {"amount": True},
    {"amount": -1}, {"amount": 100000001},
])
def test_rejects_live_or_malformed_readback(monkeypatch, overrides):
    fake_client(monkeypatch, respond(fixture(**overrides)))
    with pytest.raises(ValueError):
        PapiSandboxReadback(KEY, sandbox_shop_verified=True)(REF)


@pytest.mark.parametrize("status,headers,body", [
    (302, {"location": "https://evil.example"}, b""),
    (401, {"content-type": "application/json"}, b'{"error":"secret"}'),
    (200, {"content-type": "text/html"}, b"<html>invalid</html>"),
    (200, {"content-type": "application/json"}, b"x" * 32769),
    (200, {"content-type": "application/json"}, b'{"data":{},"data":{}}'),
])
def test_refuses_redirect_and_bad_http_without_leaking(monkeypatch, status, headers, body):
    calls = []
    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))
    fake_client(monkeypatch, handler)
    with pytest.raises(ValueError, match="read-back unavailable"):
        PapiSandboxReadback(KEY, sandbox_shop_verified=True)(REF)
    assert calls == [PAPI_LINKS + REF]


def test_rotation_and_exact_wire_amount_end_to_end(ledger, monkeypatch):
    order = ledger.create_intent(A, "wire-regression", "MVOLA", NOW)
    reference = order["reference"]
    active = fixture(reference)
    responses = [active, fixture(reference, linkStatus="PAID",
                                paymentStatus="SUCCESS", papiPaymentReference="payment-123")]
    def handler(request):
        assert request.url == httpx.URL(PAPI_LINKS + reference)
        raw = json.dumps({"data": responses.pop(0)}).encode()
        return httpx.Response(200, headers={"content-type": "application/json"},
                              stream=httpx.ByteStream(raw))
    fake_client(monkeypatch, handler)
    reader = PapiSandboxReadback(KEY, sandbox_shop_verified=True)
    ledger.bind_sandbox_readback(A, reference, reader(reference))
    callback, _ = paid(order, active)
    callback.update(amount=25000.0, fee=0.0)
    raw = json.dumps(callback).encode()
    header = signed(raw) + ",v1=" + "b"*64
    assert verify_signature(raw, header, SECRET, int(NOW.timestamp()))
    t, valid = signed(raw).split(",")
    assert verify_signature(raw, t + ",v1=" + "b"*64 + "," + valid, SECRET, int(NOW.timestamp()))
    assert not verify_signature(raw, header + ",v1=" + "c"*64, SECRET, int(NOW.timestamp()))
    result = process_signed_callback(ledger, raw, header, SECRET, NOW, reader)
    assert result["plan"] == "pro" and result["sandbox"] is True
    assert ledger.usage(B, NOW)["plan"] == "free"
    assert not responses


def test_fractional_wire_amount_is_not_rounded(ledger):
    order = ledger.create_intent(A, "fractional-regression", "MVOLA", NOW)
    callback, _ = paid(order, fixture(order["reference"]))
    raw = json.dumps(callback).replace('"amount": 25000', '"amount": 25000.0000000000001').encode()
    with pytest.raises(ValueError, match="Invalid MGA amount"):
        process_signed_callback(ledger, raw, signed(raw), SECRET, NOW,
                                lambda _: pytest.fail("Provider must not be called"))
