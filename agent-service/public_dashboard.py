"""Sandbox dashboard data contract, intentionally not an HTTP route."""
from dataclasses import dataclass
from datetime import datetime

from commercial_store import FREE_MONTHLY_CREDITS, PRO_USD_CENTS, SandboxLedger, _time, _account
from tenant_policy import TenantContext, AccessDenied


def user_dashboard(ledger: SandboxLedger, ctx: TenantContext, now: datetime) -> dict:
    """Only the authenticated account's sanitized usage and order history."""
    if not isinstance(ctx, TenantContext):
        raise AccessDenied("Authenticated account required.")
    with ledger._transaction() as db:
        stamp, month = _time(now)
        state = ledger._state(db, ctx.account, stamp, month)
        orders = db.execute(
            """SELECT reference,provider,amount_mga,created_at,settled_at
               FROM sandbox_orders WHERE account_id=?
               ORDER BY created_at DESC,reference DESC LIMIT 50""", (ctx.account,)
        ).fetchall()
        history = [{**dict(row), "currency": "MGA",
                    "status": "paid_test" if row["settled_at"] is not None else "pending_test"}
                   for row in orders]
    return {
        "environment": "sandbox", "checkout_enabled": False,
        "pricing": {"free_monthly_credits": FREE_MONTHLY_CREDITS,
                    "pro_monthly_usd_cents": PRO_USD_CENTS, "pro_monthly_credits": None},
        "usage": state, "history": history,
    }


@dataclass(frozen=True)
class VerifiedAdminContext:
    """Internal principal; construct only from separately verified admin authorization."""
    account: str
    role: str

    def __post_init__(self):
        _account(self.account)
        if self.role != "billing-admin":
            raise AccessDenied("Admin access required.")


def admin_dashboard(ledger: SandboxLedger, ctx: VerifiedAdminContext, now: datetime) -> dict:
    if not isinstance(ctx, VerifiedAdminContext):
        raise AccessDenied("Admin access required.")
    stamp, month = _time(now)
    with ledger._transaction() as db:
        account_count, active_pro = db.execute(
            "SELECT count(*), coalesce(sum(CASE WHEN sandbox_pro_until > ? THEN 1 ELSE 0 END),0) FROM accounts", (stamp,)
        ).fetchone()
        usage = db.execute(
            "SELECT coalesce(sum(used),0) FROM monthly_usage WHERE month=?", (month,)
        ).fetchone()[0]
        order_count, settled_count = db.execute(
            "SELECT count(*),coalesce(sum(CASE WHEN settled_at IS NOT NULL THEN 1 ELSE 0 END),0) FROM sandbox_orders"
        ).fetchone()
    # No real revenue, identities, tokens or browser content in this view.
    return {"environment": "sandbox", "accounts": account_count,
            "active_test_pro": active_pro, "month": month, "actions": usage,
            "test_orders": order_count, "settled_test_orders": settled_count}
