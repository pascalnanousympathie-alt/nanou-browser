"""External website account service, never an MCP tool or owner integration.

Use an independent sandbox database. The caller authenticates each request.
Subscriptions are prepaid periods, with no recurring debit authorization.
"""
from commercial_store import _time
from tenant_policy import TenantContext, AccessDenied
from public_dashboard import user_dashboard

DDL = (
    """CREATE TABLE IF NOT EXISTS sandbox_requests (
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    kind TEXT NOT NULL CHECK(kind IN ('erase','refund','support')),
    target TEXT NOT NULL, requested_at BIGINT NOT NULL,
    resolved_at BIGINT, resolution TEXT UNIQUE,
    PRIMARY KEY(account_id,kind,target))""",
    """CREATE TABLE IF NOT EXISTS sandbox_testnet (
    invoice TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id),
    asset TEXT NOT NULL CHECK(asset IN ('ETH','USDC','EURC')),
    recipient TEXT NOT NULL UNIQUE, units BIGINT NOT NULL CHECK(units>0),
    created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL,
    txid TEXT UNIQUE, settled_at BIGINT,
    CHECK((txid IS NULL)=(settled_at IS NULL)))""",
)
PERIOD = 30 * 86400


def install(ledger):
    """Run only during isolated provisioning or on synthetic databases."""
    with ledger._transaction() as db:
        for sql in DDL:
            db.execute(sql)


def owner_of(ctx):
    if not isinstance(ctx, TenantContext):
        raise AccessDenied("Authentication required.")
    return ctx.account


def request_help(ledger, ctx, kind, target, now):
    owner = owner_of(ctx)
    stamp, _ = _time(now)
    if kind not in ("refund", "erase", "support") or not isinstance(target, str):
        raise ValueError("Invalid request.")
    with ledger._transaction() as db:
        ledger._ensure_account(db, owner)
        if kind == "refund":
            if not db.execute("""SELECT 1 FROM sandbox_orders WHERE reference=? AND
                    account_id=? AND settled_at IS NOT NULL""", (target, owner)).fetchone():
                raise AccessDenied("Receipt unavailable.")
        elif target:
            raise ValueError("Unexpected reference.")
        db.execute("""INSERT INTO sandbox_requests(account_id,kind,target,requested_at)
            VALUES(?,?,?,?) ON CONFLICT(account_id,kind,target) DO NOTHING""",
            (owner, kind, target, stamp))
        return db.execute("""SELECT requested_at,resolved_at FROM sandbox_requests
            WHERE account_id=? AND kind=? AND target=?""", (owner, kind, target)).fetchone()[0]


def record_test_refund(ledger, ctx, ref, verified, now):
    """Operator-only offline refund result. Never accept this data from the web.

    No transfer or provider API. Remove the refunded grant and replay the
    remaining prepaid intervals in event order, including Sepolia test grants.
    """
    owner = owner_of(ctx)
    stamp, _ = _time(now)
    with ledger._transaction() as db:
        order = db.execute("""SELECT o.amount_mga,o.payment_reference,r.resolution,r.requested_at
            FROM sandbox_orders o JOIN sandbox_requests r ON r.account_id=o.account_id
            AND r.target=o.reference AND r.kind='refund' WHERE o.reference=? AND o.account_id=?
            AND o.settled_at IS NOT NULL""", (ref, owner)).fetchone()
        if (not order or not isinstance(verified, dict) or verified.get("sandbox") is not True
                or verified.get("status") != "REFUNDED" or verified.get("currency") != "MGA"
                or type(verified.get("amount")) is not int or verified["amount"] != order[0]
                or verified.get("payment") != order[1] or stamp < order[3]):
            raise ValueError("Refund not verified.")
        if order[2]:
            return False
        db.execute("""UPDATE sandbox_requests SET resolved_at=?,resolution=?
            WHERE account_id=? AND kind='refund' AND target=?""", (stamp, order[1], owner, ref))
        grants = db.execute("""SELECT o.settled_at FROM sandbox_orders o
            WHERE o.account_id=? AND o.settled_at IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM sandbox_requests r WHERE r.account_id=o.account_id AND r.kind='refund'
                AND r.target=o.reference AND r.resolved_at IS NOT NULL)
            UNION ALL SELECT settled_at FROM sandbox_testnet WHERE account_id=?
            AND settled_at IS NOT NULL ORDER BY 1""", (owner, owner)).fetchall()
        end = 0
        for grant in grants:
            end = max(end, grant[0]) + PERIOD
        db.execute("UPDATE accounts SET sandbox_pro_until=? WHERE account_id=?", (end, owner))
        return True


def dashboard(ledger, ctx, now):
    owner = owner_of(ctx)
    stamp, _ = _time(now)
    result = user_dashboard(ledger, ctx, now)
    with ledger._transaction() as db:
        requests = db.execute("""SELECT kind,target,requested_at,resolved_at FROM sandbox_requests
            WHERE account_id=? ORDER BY requested_at DESC LIMIT 100""", (owner,)).fetchall()
        invoices = db.execute("""SELECT invoice,asset,units,created_at,expires_at,settled_at
            FROM sandbox_testnet WHERE account_id=? ORDER BY created_at DESC LIMIT 50""", (owner,)).fetchall()
    refunds = {x[1]: ("refunded_test" if x[3] is not None else "refund_requested")
               for x in requests if x[0] == "refund"}
    for order in result["history"]:
        if order["reference"] in refunds:
            order["status"] = refunds[order["reference"]]
    result.update(automatic_debit=False, period_days=30, requests=[dict(x) for x in requests],
                  testnet=[{**dict(x), "status": "confirmed_testnet" if x[5] is not None else
                            "expired" if stamp >= x[4] else "pending"} for x in invoices])
    return result


def receipt(ledger, ctx, ref):
    """Proof of sandbox settlement only. Not a tax invoice or proof of real funds."""
    with ledger._transaction() as db:
        row = db.execute("""SELECT o.reference,o.provider,o.amount_mga,o.settled_at,r.resolved_at
            FROM sandbox_orders o LEFT JOIN sandbox_requests r ON r.account_id=o.account_id
              AND r.kind='refund' AND r.target=o.reference
            WHERE o.account_id=? AND o.reference=? AND o.settled_at IS NOT NULL""",
                         (owner_of(ctx), ref)).fetchone()
        if row is None:
            raise AccessDenied("Receipt unavailable.")
        return {**dict(row), "currency": "MGA", "sandbox": True, "fiscal": False}
