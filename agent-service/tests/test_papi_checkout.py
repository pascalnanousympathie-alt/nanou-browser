from concurrent.futures import ThreadPoolExecutor
import json

import httpx
import pytest

from papi_sandbox_checkout import PapiSandboxCheckout
from papi_sandbox_readback import PAPI_LINKS
from test_commercial_store import A, B, NOW, QUOTE, TOKEN, ledger

KEY = "synthetic-sandbox-api-key"
CODE = "TEST1"
LINK = "https://payment-form.papi.mg/TEST1/payments/aaa.bbb.ccc/mobile/MVOLA"


def install_transport(monkeypatch, *, post=None, get=None, post_status=200, notification_url=None):
    calls = []
    def handler(request):
        assert request.headers["Token"] == KEY
        calls.append(request.method)
        if request.method == "POST":
            assert str(request.url) == PAPI_LINKS.rstrip("/")
            body = json.loads(request.content)
            assert body["amount"] == QUOTE and body["currency"] == "MGA"
            assert body["provider"] == "MVOLA"
            assert "payerPhone" not in body
            if notification_url is None:
                assert "notificationUrl" not in body
            else:
                assert body["notificationUrl"] == notification_url
            handler.reference = body["reference"]
            data = {"amount": float(QUOTE), "currency": "MGA", "displayCurrency": "MGA",
                    "paymentReference": handler.reference, "paymentLink": LINK,
                    "notificationToken": TOKEN, "notificationUrl": notification_url,
                    **(post or {})}
            status = post_status
        else:
            assert str(request.url) == PAPI_LINKS + handler.reference
            data = {"isTestMode": True, "merchantPaymentReference": handler.reference,
                    "notificationToken": TOKEN, "amount": float(QUOTE), "currency": "MGA",
                    "paymentMethod": None, "linkStatus": "ACTIVE", "paymentStatus": None,
                    "papiPaymentReference": None, **(get or {})}
            status = 200
        return httpx.Response(status, headers={"content-type": "application/json"},
                              stream=httpx.ByteStream(json.dumps({"data": data}).encode()))
    original = httpx.Client
    def client(**kwargs):
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        return original(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr("httpx.Client", client)
    return calls


def checkout():
    return PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True)


def test_checkout_requires_verified_shop():
    with pytest.raises(ValueError):
        PapiSandboxCheckout(KEY, shop_code=CODE)
    with pytest.raises(ValueError):
        PapiSandboxCheckout(KEY, shop_code="../", sandbox_shop_verified=True)


def test_verified_checkout_binds_then_rejects_second_post(ledger, monkeypatch):
    calls = install_transport(monkeypatch)
    c = checkout()
    result = c.create(ledger, A, "checkout-123", "MVOLA", NOW)
    assert result["payment_url"] == LINK and result["sandbox"] is True
    assert "notificationToken" not in result
    assert calls == ["POST", "GET"]
    assert ledger.usage(A, NOW)["plan"] == "free"
    assert ledger.usage(B, NOW)["plan"] == "free"
    with pytest.raises(ValueError):
        c.create(ledger, A, "checkout-123", "MVOLA", NOW)
    assert calls == ["POST", "GET"]


@pytest.mark.parametrize("post,get,expected", [
    ({"paymentLink": "https://other.example/pay"}, {}, ["POST"]),
    ({"paymentLink": LINK.replace("TEST1", "OTHER")}, {}, ["POST"]),
    ({"amount": 25000.5}, {}, ["POST"]),
    ({"currency": "USD"}, {}, ["POST"]),
    ({}, {"isTestMode": False}, ["POST", "GET"]),
    ({}, {"linkStatus": "PAID"}, ["POST", "GET"]),
    ({}, {"notificationToken": "different-synthetic-token"}, ["POST", "GET"]),
])
def test_refuses_unverified_and_never_reissues(ledger, monkeypatch, post, get, expected):
    calls = install_transport(monkeypatch, post=post, get=get)
    c = checkout()
    with pytest.raises(ValueError):
        c.create(ledger, A, "checkout-123", "MVOLA", NOW)
    with pytest.raises(ValueError):
        c.create(ledger, A, "checkout-123", "MVOLA", NOW)
    assert calls == expected
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_ambiguous_provider_error_is_not_retried(ledger, monkeypatch):
    calls = install_transport(monkeypatch, post_status=503)
    c = checkout()
    for _ in range(2):
        with pytest.raises(ValueError):
            c.create(ledger, A, "checkout-123", "MVOLA", NOW)
    assert calls == ["POST"]


def test_rejects_card_before_provider_request(ledger, monkeypatch):
    calls = install_transport(monkeypatch)
    with pytest.raises(ValueError):
        checkout().create(ledger, A, "checkout-123", "BRED", NOW)
    assert not calls


def test_claim_is_atomic_and_tenant_bound(ledger):
    order = ledger.create_intent(A, "checkout-123", "MVOLA", NOW)
    with pytest.raises(ValueError):
        ledger.claim_sandbox_checkout(B, order["reference"], NOW)
    def claim(_):
        try:
            ledger.claim_sandbox_checkout(A, order["reference"], NOW)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(claim, range(16))) == 1


CALLBACK = "https://synthetic-qa.trycloudflare.com/sandbox/papi/notify"


def test_verified_callback_is_sent_and_echoed(ledger, monkeypatch):
    calls = install_transport(monkeypatch, notification_url=CALLBACK)
    c = PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=CALLBACK, sandbox_callback_verified=True)
    result = c.create(ledger, A, "callback-123", "MVOLA", NOW)
    assert result["sandbox"] is True and calls == ["POST", "GET"]
    assert ledger.usage(A, NOW)["plan"] == "free"


@pytest.mark.parametrize("url", [
    "http://synthetic-qa.trycloudflare.com/sandbox/papi/notify",
    "https://localhost/sandbox/papi/notify",
    "https://synthetic-qa.trycloudflare.com.evil.example/sandbox/papi/notify",
    "https://user@synthetic-qa.trycloudflare.com/sandbox/papi/notify",
    CALLBACK + "?secret=synthetic",
    CALLBACK + "#fragment",
    "https://synthetic-qa.trycloudflare.com:443/sandbox/papi/notify",
    "https://synthetic-qa.trycloudflare.com/other",
])
def test_callback_rejects_non_dedicated_urls(url):
    with pytest.raises(ValueError):
        PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=url, sandbox_callback_verified=True)


def test_callback_requires_independent_verification():
    with pytest.raises(ValueError):
        PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=CALLBACK)


@pytest.mark.parametrize("echo", [None, "https://different.trycloudflare.com/sandbox/papi/notify"])
def test_callback_echo_mismatch_does_not_expose_checkout(ledger, monkeypatch, echo):
    calls = install_transport(monkeypatch, notification_url=CALLBACK,
                              post={"notificationUrl": echo})
    c = PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=CALLBACK, sandbox_callback_verified=True)
    for _ in range(2):
        with pytest.raises(ValueError):
            c.create(ledger, A, "callback-123", "MVOLA", NOW)
    assert calls == ["POST"]
    assert ledger.usage(A, NOW)["plan"] == "free"


STABLE_ORIGIN = "https://nanou-browser-papi-sandbox-test.onrender.com"


def test_stable_callback_requires_exact_operator_pin(ledger, monkeypatch):
    url = STABLE_ORIGIN + "/sandbox/papi/notify"
    calls = install_transport(monkeypatch, notification_url=url)
    c = PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=url, sandbox_callback_verified=True,
                            stable_callback_origin=STABLE_ORIGIN)
    assert c.create(ledger, A, "stable-123", "MVOLA", NOW)["sandbox"]
    assert calls == ["POST", "GET"]


@pytest.mark.parametrize("origin,url", [
    ("https://nanou-browser.onrender.com", "https://nanou-browser.onrender.com/sandbox/papi/notify"),
    (STABLE_ORIGIN, "https://other.onrender.com/sandbox/papi/notify"),
    (STABLE_ORIGIN, STABLE_ORIGIN + "/sandbox/papi/notify?x=1"),
    (STABLE_ORIGIN, STABLE_ORIGIN + "/sandbox/papi/notify#x"),
    (STABLE_ORIGIN, STABLE_ORIGIN + "/elsewhere"),
    ("https://nanou-browser-papi-sandbox-test.onrender.com.evil.example", "https://nanou-browser-papi-sandbox-test.onrender.com.evil.example/sandbox/papi/notify"),
    (STABLE_ORIGIN, None),
    (None, STABLE_ORIGIN + "/sandbox/papi/notify"),
])
def test_stable_callback_refuses_unpinned_or_unrelated_hosts(origin, url):
    with pytest.raises(ValueError):
        PapiSandboxCheckout(KEY, shop_code=CODE, sandbox_shop_verified=True,
                            notification_url=url, sandbox_callback_verified=True,
                            stable_callback_origin=origin)
