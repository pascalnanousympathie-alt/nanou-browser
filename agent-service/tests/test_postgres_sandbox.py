"""Run against a newly initialized, dedicated local test database only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from uuid import uuid4

import pytest

DSN = os.environ.get("NANOU_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="requires dedicated PostgreSQL sandbox test database")


@pytest.fixture
def store():
    from postgres_sandbox import PostgresSandboxLedger
    from commercial_store import account_id
    owner = account_id("https://issuer.example/", str(uuid4()))
    other = account_id("https://issuer.example/", str(uuid4()))
    return PostgresSandboxLedger(DSN, pro_price_mga=25000), owner, other


NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def test_requires_dedicated_database_name_before_connecting():
    from postgres_sandbox import PostgresSandboxLedger
    with pytest.raises(ValueError, match="separate"):
        PostgresSandboxLedger("host=localhost user=test dbname=postgres", pro_price_mga=25000)


def test_pg_quota_atomic_across_connections_and_reopen(store):
    from postgres_sandbox import PostgresSandboxLedger
    ledger, a, b = store
    ledger.consume(a, NOW)
    with ledger._transaction() as db:
        db.execute("UPDATE monthly_usage SET used=995 WHERE account_id=?", (a,))
    with ThreadPoolExecutor(max_workers=5) as pool:
        decisions = list(pool.map(lambda _: ledger.consume(a, NOW), range(15)))
    assert sum(x["allowed"] for x in decisions) == 5
    reopened = PostgresSandboxLedger(DSN, pro_price_mga=25000)
    assert reopened.usage(a, NOW)["used"] == 1000
    assert reopened.usage(b, NOW)["remaining"] == 1000
    assert reopened.consume(a, datetime(2027, 1, 1, tzinfo=timezone.utc))["remaining"] == 999


def test_pg_sandbox_payment_settlement_and_dashboard(store):
    from postgres_sandbox import PostgresSandboxLedger
    from tenant_policy import TenantContext, SandboxTenantGate, AccessDenied
    from public_dashboard import user_dashboard, admin_dashboard, VerifiedAdminContext
    ledger, a, b = store
    order = ledger.create_intent(a, "request-test-123", "MVOLA", NOW)
    assert ledger.create_intent(a, "request-test-123", "MVOLA", NOW) == order
    with pytest.raises(ValueError):
        ledger.claim_sandbox_checkout(b, order["reference"], NOW)
    with ThreadPoolExecutor(max_workers=5) as pool:
        def claim(_):
            try:
                ledger.claim_sandbox_checkout(a, order["reference"], NOW)
                return True
            except ValueError:
                return False
        assert sum(pool.map(claim, range(10))) == 1
    token = "synthetic-notification-token"
    readback = {"isTestMode": True, "merchantPaymentReference": order["reference"],
                "amount": 25000, "currency": "MGA", "paymentMethod": "MVOLA",
                "notificationToken": token, "linkStatus": "ACTIVE", "paymentStatus": None}
    with pytest.raises(ValueError):
        ledger.bind_sandbox_readback(b, order["reference"], readback)
    ledger.bind_sandbox_readback(a, order["reference"], readback)
    payref = "test-" + str(uuid4())
    callback = {"merchantPaymentReference": order["reference"], "paymentReference": payref,
                "amount": 25000, "currency": "MGA", "paymentMethod": "MVOLA",
                "notificationToken": token, "paymentStatus": "SUCCESS", "fee": 0}
    paid = {**readback, "linkStatus": "PAID", "paymentStatus": "SUCCESS",
            "papiPaymentReference": payref}
    with pytest.raises(ValueError):
        ledger.settle_verified_sandbox(callback, {**paid, "isTestMode": False}, NOW)
    assert ledger._reconcile_authenticated_sandbox(a, order["reference"], paid, NOW)["duplicate"] is False
    with ledger._transaction() as db:
        assert db.execute("SELECT 1 FROM sandbox_verified_callbacks WHERE reference=?", (order["reference"],)).fetchone() is None
    reopened = PostgresSandboxLedger(DSN, pro_price_mga=25000, initialize=False)
    with pytest.raises(ValueError):
        reopened.claim_sandbox_checkout(a, order["reference"], NOW)
    assert reopened.settle_verified_sandbox(callback, paid, NOW)["duplicate"] is True
    assert reopened.settle_verified_sandbox(callback, paid, NOW)["duplicate"] is True
    with reopened._transaction() as db:
        assert db.execute("SELECT count(*) FROM sandbox_verified_callbacks WHERE reference=?", (order["reference"],)).fetchone()[0] == 1
    assert reopened.usage(a, NOW)["plan"] == "pro"
    assert reopened.usage(b, NOW)["plan"] == "free"
    view = user_dashboard(reopened, TenantContext(a), NOW)
    assert view["history"][0]["reference"] == order["reference"]
    assert "notification_digest" not in view["history"][0]
    assert user_dashboard(reopened, TenantContext(b), NOW)["history"] == []
    assert admin_dashboard(reopened, VerifiedAdminContext(a, "billing-admin"), NOW)["active_test_pro"] >= 1
    gate = SandboxTenantGate(reopened)
    resource = str(uuid4())
    gate.bind_created(TenantContext(a), "session", resource)
    gate.require(TenantContext(a), "session", resource)
    with pytest.raises(AccessDenied):
        gate.require(TenantContext(b), "session", resource)
