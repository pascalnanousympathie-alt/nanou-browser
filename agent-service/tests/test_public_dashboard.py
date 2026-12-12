from datetime import datetime, timezone
import json

import pytest

from commercial_store import SandboxLedger, account_id
from tenant_policy import TenantContext, AccessDenied
from public_dashboard import user_dashboard, admin_dashboard, VerifiedAdminContext

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
A = TenantContext(account_id("https://issuer.example/", "a"))
B = TenantContext(account_id("https://issuer.example/", "b"))


def test_user_dashboard_is_scoped_and_no_secrets(tmp_path):
    ledger = SandboxLedger(tmp_path / "sandbox.sqlite", pro_price_mga=25000)
    ledger.consume(A.account, NOW)
    order_a = ledger.create_intent(A.account, "request-a", "MVOLA", NOW)
    order_b = ledger.create_intent(B.account, "request-b", "BRED", NOW)
    ledger.bind_sandbox_readback(A.account, order_a["reference"], {
        "isTestMode": True, "merchantPaymentReference": order_a["reference"],
        "notificationToken": "synthetic-notification-token",
        "amount": 25000, "currency": "MGA", "paymentMethod": "MVOLA",
        "linkStatus": "ACTIVE", "paymentStatus": None,
    })
    with pytest.raises(AccessDenied):
        user_dashboard(ledger, {'account': A.account}, NOW)
    view = user_dashboard(ledger, A, NOW)
    assert view["pricing"]["pro_monthly_usd_cents"] == 500
    assert view["usage"]["remaining"] == 999
    assert view["checkout_enabled"] is False
    assert [row["reference"] for row in view["history"]] == [order_a["reference"]]
    serialized = json.dumps(view)
    for forbidden in (order_b["reference"], "notification_digest", "notificationToken",
                      "synthetic-notification-token", B.account, A.account):
        assert forbidden not in serialized


def test_admin_dashboard_requires_separate_admin_and_is_aggregated(tmp_path):
    ledger = SandboxLedger(tmp_path / "sandbox.sqlite", pro_price_mga=25000)
    ledger.consume(A.account, NOW)
    ledger.consume(B.account, NOW)
    ledger.create_intent(A.account, "request-a", "MVOLA", NOW)
    with pytest.raises(AccessDenied):
        admin_dashboard(ledger, A, NOW)
    with pytest.raises(AccessDenied):
        VerifiedAdminContext(A.account, "user")
    view = admin_dashboard(ledger, VerifiedAdminContext(A.account, "billing-admin"), NOW)
    assert view == {"environment": "sandbox", "accounts": 2, "active_test_pro": 0,
                    "month": "2026-12", "actions": 2, "test_orders": 1, "settled_test_orders": 0}
    assert A.account not in json.dumps(view) and B.account not in json.dumps(view)
