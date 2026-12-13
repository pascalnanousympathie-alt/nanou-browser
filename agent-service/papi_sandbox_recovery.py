"""Bounded operator-only recovery for known, already-bound Sandbox checkouts.

Never creates a checkout, accepts payer input, replays a POST, grants live
entitlements, or manufactures a signed callback receipt. Not an MCP/HTTP tool.
"""
from papi_sandbox_readback import (
    PapiReadbackUnavailable, PapiSandboxReadback, REFERENCE,
)


def reconcile_known_orders(ledger, reader, references, now):
    """Return aggregate counts, not identities, tokens or provider payloads.

    Operators select at most 20 exact references. The ledger determines their
    owners. Network calls occur outside the database transaction. The existing
    atomic settlement handles a race with the authentic webhook.
    """
    if (not isinstance(references, (list, tuple)) or not 1 <= len(references) <= 20
            or any(not isinstance(ref, str) or not REFERENCE.fullmatch(ref) for ref in references)
            or len(set(references)) != len(references)
            or type(reader) is not PapiSandboxReadback):
        raise ValueError("Invalid bounded Sandbox recovery request.")
    counts = {"selected": len(references), "recovered": 0, "duplicate": 0,
              "already_settled": 0, "not_ready": 0, "not_paid": 0,
              "rejected": 0, "provider_unavailable": 0, "unprocessed": 0}
    for index, ref in enumerate(references):
        with ledger._transaction() as db:
            row = db.execute(
                """SELECT o.account_id,o.notification_digest,o.settled_at
                   FROM sandbox_orders o
                   JOIN sandbox_checkout_attempts a ON a.reference=o.reference
                   WHERE o.reference=?""", (ref,)).fetchone()
        if row is None or not row[1]:
            counts["not_ready"] += 1
            continue
        if row[2] is not None:
            counts["already_settled"] += 1
            continue
        try:
            data = reader(ref)
        except PapiReadbackUnavailable:
            counts["provider_unavailable"] += 1
            counts["unprocessed"] = len(references) - index - 1
            break
        except ValueError:
            counts["rejected"] += 1
            continue
        if data["linkStatus"] != "PAID" or data["paymentStatus"] != "SUCCESS":
            counts["not_paid"] += 1
            continue
        try:
            result = ledger._reconcile_authenticated_sandbox(row[0], ref, data, now)
        except ValueError:
            counts["rejected"] += 1
            continue
        counts["duplicate" if result["duplicate"] else "recovered"] += 1
    return counts
