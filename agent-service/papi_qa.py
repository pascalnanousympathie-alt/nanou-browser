"""Sandbox-only provider smoke and bounded read-only reconciliation.

No HTTP route can initiate a payment. The hosted form smoke
only generates forms. Direct mobile test fixtures require a separate opt-in.
"""
import asyncio
from datetime import datetime, timezone

from commercial_store import account_id
from papi_sandbox_checkout import MOBILE, PapiSandboxCheckout
from papi_sandbox_readback import PapiReadbackUnavailable, PapiSandboxReadback
from papi_sandbox_recovery import reconcile_known_orders

ORIGIN = "https://nanou-browser-papi-sandbox.onrender.com"
OWNER = account_id("https://fixture.invalid/", "papi-checkout-check")
BATCH = "hosted-qa-v1"


def verify_shop(ledger, reader):
    # Require fresh sandbox evidence for the very same credential and a
    # previously verified signed order before any form can be generated.
    with ledger._transaction() as db:
        order = db.execute("""SELECT o.reference,o.provider,o.amount_mga,o.payment_reference
            FROM sandbox_orders o JOIN sandbox_verified_callbacks c ON o.reference=c.reference
            WHERE o.settled_at IS NOT NULL AND o.request_key<>'direct-sandbox-v1' ORDER BY c.received_at DESC LIMIT 1""").fetchone()
    if order is None:
        return False
    data = reader(order[0])
    return (data.get("isTestMode") is True and data.get("paymentStatus") == "SUCCESS"
            and data.get("linkStatus") == "PAID" and data.get("currency") == "MGA"
            and data.get("merchantPaymentReference") == order[0]
            and data.get("paymentMethod") == order[1] and data.get("amount") == order[2]
            and data.get("papiPaymentReference") == order[3])


def check_forms(ledger, key, status, now):
    if ledger.pro_price_mga != 300:
        raise ValueError("Smoke amount mismatch.")
    client = PapiSandboxCheckout(key, shop_code="NBSBX", sandbox_shop_verified=True,
                                 notification_url=ORIGIN + "/sandbox/papi/notify",
                                 sandbox_callback_verified=True, stable_callback_origin=ORIGIN)
    for provider in sorted(MOBILE | {"BRED"}):
        request = BATCH + "-" + provider
        with ledger._transaction() as db:
            row = db.execute("""SELECT o.notification_digest IS NOT NULL,
                a.reference IS NOT NULL FROM sandbox_orders o
                LEFT JOIN sandbox_checkout_attempts a ON a.reference=o.reference
                WHERE o.account_id=? AND o.request_key=?""", (OWNER, request)).fetchone()
        if row and row[1]:
            status[provider] = "previously_bound" if row[0] else "needs_review"
            continue
        try:
            # BRED is hosted-only. Never return a card URL from this smoke.
            client.probe_hosted_form(ledger, OWNER, request, provider, now)
            status[provider] = "bound"
        except PapiReadbackUnavailable:
            status[provider] = "unavailable"
            break
        except ValueError:
            status[provider] = "unverified"


def recover_recent(ledger, reader, now, cursor=""):
    # Fixed, recent window and keyset rotation so stale pending links cannot
    # monopolize every sweep. Never process unbound attempts or retry a POST.
    with ledger._transaction() as db:
        rows = db.execute("""SELECT o.reference FROM sandbox_orders o
            JOIN sandbox_checkout_attempts a ON a.reference=o.reference
            WHERE o.settled_at IS NULL AND o.notification_digest IS NOT NULL AND o.request_key<>?
              AND o.created_at>=? AND o.created_at<=? AND o.reference>?
            ORDER BY o.reference LIMIT 5""",
            ("direct-sandbox-v1", int(now.timestamp()) - 86400, int(now.timestamp()) - 30, cursor)).fetchall()
    refs = [r[0] for r in rows]
    if not refs:
        return "", "idle"
    counts = reconcile_known_orders(ledger, reader, refs, now)
    outcome = ("unavailable" if counts["provider_unavailable"] else
               "review" if counts["rejected"] else "checked")
    return refs[-1] if len(refs) == 5 else "", outcome


async def background(ledger, key, status, smoke, direct):
    reader = PapiSandboxReadback(key, sandbox_shop_verified=True)
    if smoke or direct:
        try:
            if await asyncio.to_thread(verify_shop, ledger, reader):
                status["shop"] = "verified_test"
                if smoke:
                    await asyncio.to_thread(check_forms, ledger, key, status, datetime.now(timezone.utc))
                if direct:
                    from papi_direct_qa import run
                    status["direct"] = {}
                    await run(ledger, reader, key, status["direct"], initiate_new=direct == "initiate")
            else:
                status["shop"] = "unverified"
        except Exception:
            status["smoke"] = "blocked"
    cursor = ""
    while True:
        try:
            cursor, status["recovery"] = await asyncio.to_thread(
                recover_recent, ledger, reader, datetime.now(timezone.utc), cursor)
        except Exception:
            status["recovery"] = "unavailable"
        await asyncio.sleep(600 if status["recovery"] == "unavailable" else 180)


def with_recovery(receiver, ledger, key, smoke=False, direct=False):
    status = {"recovery": "starting"}

    async def app(scope, receive, send):
        if scope["type"] != "lifespan":
            return await receiver(scope, receive, send)
        task = asyncio.create_task(background(ledger, key, status, smoke, direct))
        try:
            await receiver(scope, receive, send)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    app.qa = status
    return app
