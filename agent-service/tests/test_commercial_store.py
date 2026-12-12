from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import sqlite3

import pytest

from commercial_store import SandboxLedger, FREE_MONTHLY_CREDITS, PRO_USD_CENTS, PROVIDERS, account_id
from papi_sandbox_signature import verify_signature, process_signed_callback

NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
NEXT_MONTH = datetime(2027, 1, 1, tzinfo=timezone.utc)
# Synthetic test quote and token only; not a real exchange rate or merchant value.
QUOTE = 25000
TOKEN = "synthetic-notification-token"
SECRET = "pwhsec_" + "a" * 64
A = account_id("https://issuer.example/", "user-a")
B = account_id("https://issuer.example/", "user-b")


@pytest.fixture
def ledger(tmp_path):
    return SandboxLedger(tmp_path / "local-synthetic-billing.sqlite", pro_price_mga=QUOTE)


def create_order(ledger, owner=A, key="request-123", provider="MVOLA"):
    order = ledger.create_intent(owner, key, provider, NOW)
    active = {
        "isTestMode": True, "merchantPaymentReference": order["reference"],
        "notificationToken": TOKEN, "amount": QUOTE, "currency": "MGA",
        "paymentMethod": provider, "linkStatus": "ACTIVE", "paymentStatus": None,
    }
    ledger.bind_sandbox_readback(owner, order["reference"], active)
    return order, active


def paid(order, active, payment_reference="payment-123"):
    callback = {
        "merchantPaymentReference": order["reference"], "paymentReference": payment_reference,
        "notificationToken": TOKEN, "amount": QUOTE, "currency": "MGA",
        "paymentMethod": order["provider"], "paymentStatus": "SUCCESS", "fee": 0,
    }
    readback = {**active, "linkStatus": "PAID", "paymentStatus": "SUCCESS",
                "papiPaymentReference": payment_reference}
    return callback, readback


def signed(body, now=NOW):
    timestamp = str(int(now.timestamp()))
    return "t=" + timestamp + ",v1=" + hmac.new(
        SECRET.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()


def test_product_contract():
    assert FREE_MONTHLY_CREDITS == 1000
    assert PRO_USD_CENTS == 500
    assert PROVIDERS == {"MVOLA", "ORANGE_MONEY", "AIRTEL_MONEY", "BRED"}


def test_identity_separation():
    assert A != B
    assert A != account_id("https://other.example/", "user-a")
    with pytest.raises(ValueError):
        account_id("https://issuer.example/", "bad\0subject")


def test_initial_usage_and_account_isolation(ledger):
    assert ledger.usage(A, NOW)["remaining"] == 1000
    assert ledger.consume(A, NOW)["remaining"] == 999
    assert ledger.usage(B, NOW)["remaining"] == 1000
    with pytest.raises(ValueError):
        ledger.consume("invalid", NOW)
    with pytest.raises(ValueError):
        ledger.consume(A, datetime(2026, 12, 12))


def seed_usage(ledger, count):
    ledger.consume(A, NOW)
    with sqlite3.connect(ledger.path) as db:
        db.execute("UPDATE monthly_usage SET used=? WHERE account_id=?", (count, A))


def test_cap_and_month_renewal(ledger):
    seed_usage(ledger, 999)
    assert ledger.consume(A, NOW)["allowed"] is True
    assert ledger.consume(A, NOW)["allowed"] is False
    assert ledger.usage(A, NOW)["used"] == 1000
    assert ledger.consume(A, NEXT_MONTH)["remaining"] == 999
    assert ledger.usage(A, NOW)["used"] == 1000


def test_concurrent_reservations_cannot_exceed_quota(ledger):
    seed_usage(ledger, 995)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: ledger.consume(A, NOW), range(24)))
    assert sum(r["allowed"] for r in results) == 5
    assert ledger.usage(A, NOW)["used"] == 1000
    assert ledger.usage(B, NOW)["used"] == 0


def test_durable_reopen(ledger):
    ledger.consume(A, NOW)
    reopened = SandboxLedger(ledger.path, pro_price_mga=QUOTE)
    assert reopened.usage(A, NOW)["used"] == 1


def test_checkout_idempotent_and_price_bound(ledger):
    a = ledger.create_intent(A, "request-123", "MVOLA", NOW)
    assert a == ledger.create_intent(A, "request-123", "MVOLA", NOW)
    assert a["amount_mga"] == QUOTE
    assert a["reference"] != ledger.create_intent(B, "request-123", "MVOLA", NOW)["reference"]
    with pytest.raises(ValueError):
        ledger.create_intent(A, "request-123", "BRED", NOW)
    with pytest.raises(ValueError):
        ledger.create_intent(A, "request-123", [], NOW)
    assert ledger.usage(A, NOW)["plan"] == "free"


@pytest.mark.parametrize("field,value", [
    ("isTestMode", False), ("amount", 1), ("amount", str(QUOTE)), ("currency", "USD"),
    ("paymentMethod", "BRED"), ("linkStatus", "PAID"), ("notificationToken", ""),
    ("merchantPaymentReference", "unknown"),
])
def test_bind_rejects_mismatch(ledger, field, value):
    order, active = create_order(ledger)
    with pytest.raises(ValueError):
        ledger.bind_sandbox_readback(A, order["reference"], {**active, field: value})


def test_bind_rejects_other_account_and_token_rotation(ledger):
    order, active = create_order(ledger)
    with pytest.raises(ValueError):
        ledger.bind_sandbox_readback(B, order["reference"], active)
    with pytest.raises(ValueError):
        ledger.bind_sandbox_readback(A, order["reference"],
                                     {**active, "notificationToken": "different-synthetic-token"})


def test_signed_callback_activates_only_test_account_and_is_idempotent(ledger):
    order, active = create_order(ledger)
    callback, readback = paid(order, active)
    raw = json.dumps(callback).encode()
    actual = process_signed_callback(ledger, raw, signed(raw), SECRET, NOW, lambda ref: readback)
    assert actual["sandbox"] is True
    assert actual["plan"] == "pro"
    assert actual["remaining"] is None
    assert actual["duplicate"] is False
    repeated = process_signed_callback(ledger, raw, signed(raw), SECRET, NOW, lambda ref: readback)
    assert repeated["duplicate"] is True
    assert actual["pro_until"] == repeated["pro_until"]
    assert ledger.usage(B, NOW)["plan"] == "free"
    reopened = SandboxLedger(ledger.path, pro_price_mga=QUOTE)
    assert reopened.usage(A, NOW)["plan"] == "pro"
    assert reopened.usage(A, NOW + timedelta(days=30))["plan"] == "free"


def test_test_pro_is_unlimited_and_expiry_is_enforced(ledger):
    seed_usage(ledger, 1000)
    assert not ledger.consume(A, NOW)["allowed"]
    order, active = create_order(ledger)
    callback, readback = paid(order, active)
    ledger.settle_verified_sandbox(callback, readback, NOW)
    assert ledger.consume(A, NOW)["allowed"]
    assert ledger.usage(A, NOW)["used"] == 1001
    assert ledger.usage(A, NOW + timedelta(days=30))["plan"] == "free"


def test_duplicate_provider_payment_cannot_unlock_second_account(ledger):
    order, active = create_order(ledger)
    callback, readback = paid(order, active)
    ledger.settle_verified_sandbox(callback, readback, NOW)
    second, second_active = create_order(ledger, B)
    cb, rb = paid(second, second_active)
    with pytest.raises(ValueError):
        ledger.settle_verified_sandbox(cb, rb, NOW)
    assert ledger.usage(B, NOW)["plan"] == "free"


@pytest.mark.parametrize("which,field,value", [
    ("readback", "isTestMode", False), ("readback", "linkStatus", "ACTIVE"),
    ("readback", "amount", 100), ("readback", "currency", "USD"),
    ("readback", "paymentStatus", "FAILED"), ("readback", "papiPaymentReference", "other-pay"),
    ("callback", "amount", 300), ("callback", "paymentMethod", "BRED"),
    ("callback", "notificationToken", "different-synthetic-token"), ("callback", "fee", -1),
])
def test_settlement_rejects_mismatch(ledger, which, field, value):
    order, active = create_order(ledger)
    callback, readback = paid(order, active)
    (callback if which == "callback" else readback)[field] = value
    with pytest.raises(ValueError):
        ledger.settle_verified_sandbox(callback, readback, NOW)
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_signature_and_replay_window():
    raw = b'{"test":true}'
    assert verify_signature(raw, signed(raw), SECRET, int(NOW.timestamp()))
    assert not verify_signature(raw + b"x", signed(raw), SECRET, int(NOW.timestamp()))
    assert not verify_signature(raw, signed(raw), SECRET, int(NOW.timestamp()) + 301)
    assert not verify_signature(raw, signed(raw), "wrong", int(NOW.timestamp()))
    assert not verify_signature(b"x" * 8193, signed(b"x" * 8193), SECRET, int(NOW.timestamp()))


def test_bad_signature_and_ambiguous_json_never_read_provider(ledger):
    calls = []
    readback = lambda ref: calls.append(ref)
    with pytest.raises(ValueError):
        process_signed_callback(ledger, b"{}", "invalid", SECRET, NOW, readback)
    raw = b'{"merchantPaymentReference":"a","merchantPaymentReference":"b"}'
    with pytest.raises(ValueError):
        process_signed_callback(ledger, raw, signed(raw), SECRET, NOW, readback)
    assert calls == []
