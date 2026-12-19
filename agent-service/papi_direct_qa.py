"""Single-use Papi test-shop exercise. No live or customer-facing payment API."""
import asyncio
import hmac
import re
from datetime import datetime, timezone

import httpx

from commercial_store import _digest, _time, account_id
from papi_sandbox_readback import MAX_RESPONSE_BYTES, REFERENCE, normalize_mga, strict_json
from papi_sandbox_signature import verify_signature

API = "https://app.papi.mg/engine/api/v1/payments"
PATH = "/sandbox/papi/direct-notify"
CALLBACK = "https://nanou-browser-papi-sandbox.onrender.com" + PATH
# Documented fixtures only: docs.papi.mg/docs/developper-guide/sandbox-environment/
TEST_CASES = {"MVOLA": "0341230001", "AIRTEL_MONEY": "331230001", "ORANGE_MONEY": "0321230001"}
RUN = "direct-sandbox-v1"


def actor(method):
    return account_id("https://direct.fixture.invalid/", method)


class NoAttempt(ValueError):
    pass


def call(key, ref, method=None):
    if not isinstance(ref, str) or not REFERENCE.fullmatch(ref):
        raise ValueError("Invalid reference.")
    headers = {"Token": key, "Accept": "application/json", "Accept-Encoding": "identity"}
    body = None
    if method is not None:
        body = {"reference": ref, "amount": 300, "currency": "MGA", "paymentMethod": method,
                "phoneNumber": TEST_CASES[method], "description": "Sandbox integration test",
                "clientName": "Nanou QA", "notificationUrl": CALLBACK}
        if method == "ORANGE_MONEY":
            body["temporaryCode"] = "1234"  # public example, supplied only for the test number
    with httpx.Client(follow_redirects=False, trust_env=False, timeout=6) as client:
        with client.stream("POST" if body else "GET", API if body else API + "/" + ref,
                           headers=headers, json=body) as r:
            if method is None and r.status_code == 404:
                raise NoAttempt("No payment under this reference.")
            if (r.status_code != 200 or r.headers.get("content-type", "").split(";")[0].lower()
                    != "application/json" or r.headers.get("content-encoding", "identity") != "identity"):
                raise ValueError("Provider unavailable.")
            raw = bytearray()
            for chunk in r.iter_raw(chunk_size=4096):
                if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ValueError("Provider response too large.")
                raw.extend(chunk)
    data = strict_json(bytes(raw))["data"]
    if (data.get("isTestMode", True) is not True or data["reference"] != ref
            or data["currency"] != "MGA" or normalize_mga(data["amount"]) != 300
            or data["paymentMethod"] not in TEST_CASES or data["notificationUrl"] != CALLBACK
            or not re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", data["papiPaymentReference"])
            or data["paymentStatus"] not in ("PENDING", "FAILED", "SUCCESS")):
        raise ValueError("Direct response mismatch.")
    return data


def prove_mode(ledger, reader, method, now, *, initial):
    # Same key, same shop, independent Hosted Checkout GET. The direct API
    # alone cannot establish test mode. Never invoke a POST on an expired form.
    from papi_qa import BATCH, OWNER
    with ledger._transaction() as db:
        row = db.execute("""SELECT reference,created_at,notification_digest FROM sandbox_orders
                       WHERE account_id=? AND request_key=? AND provider=? AND amount_mga=300""",
                       (OWNER, BATCH + "-" + method, method)).fetchone()
    if not row or not row[2] or (initial and not 0 <= now.timestamp() - row[1] < 3600):
        raise ValueError("No fresh test form.")
    data = reader(row[0])
    if (data.get("isTestMode") is not True or data.get("merchantPaymentReference") != row[0]
            or data.get("currency") != "MGA" or data.get("amount") != 300
            or not hmac.compare_digest(_digest(data.get("notificationToken")), row[2])
            or (initial and data.get("linkStatus") != "ACTIVE")):
        raise ValueError("Sandbox not established.")


def initiate(ledger, reader, key, method, now):
    if method not in TEST_CASES or ledger.pro_price_mga != 300:
        raise ValueError("Fixture required.")
    owner = actor(method)
    order = ledger.create_intent(owner, RUN, method, now)
    ref = order["reference"]
    with ledger._transaction() as db:
        attempted = db.execute("SELECT 1 FROM sandbox_checkout_attempts WHERE reference=?", (ref,)).fetchone()
        if attempted:
            return ref
    prove_mode(ledger, reader, method, now, initial=True)
    ledger.claim_sandbox_checkout(owner, ref, now)
    response = call(key, ref, method)
    if response["paymentMethod"] != method:
        raise ValueError("Refused method.")
    digest = _digest(response["notificationToken"])
    with ledger._transaction() as db:
        if db.execute("""UPDATE sandbox_orders SET notification_digest=?
              WHERE reference=? AND account_id=? AND notification_digest IS NULL""",
              (digest, ref, owner)).rowcount != 1:
            raise ValueError("Unbound test.")
    return ref


def confirm(ledger, reader, key, ref, now, callback=None):
    stamp, month = _time(now)
    with ledger._transaction() as db:
        row = db.execute("""SELECT o.* FROM sandbox_orders o JOIN sandbox_checkout_attempts a
                         ON a.reference=o.reference WHERE o.reference=? AND o.request_key=?""",
                         (ref, RUN)).fetchone()
    if not row:
        raise ValueError("Test not bound.")
    method = row["provider"]
    if method not in TEST_CASES or row["account_id"] != actor(method) or row["amount_mga"] != 300:
        raise ValueError("Fixture mismatch.")
    prove_mode(ledger, reader, method, now, initial=False)
    data = call(key, ref)
    if not row["notification_digest"] and data["paymentMethod"] == method:
        # Recover a response lost after the durable claim. Only an authenticated
        # GET for this exact synthetic order can bind it. Never send a new POST.
        digest = _digest(data["notificationToken"])
        with ledger._transaction() as db:
            db.execute("""UPDATE sandbox_orders SET notification_digest=? WHERE reference=?
                AND account_id=? AND request_key=? AND notification_digest IS NULL""",
                (digest, ref, actor(method), RUN))
            row = db.execute("SELECT * FROM sandbox_orders WHERE reference=?", (ref,)).fetchone()
    if (data["paymentMethod"] != method or
            not hmac.compare_digest(_digest(data["notificationToken"]), row["notification_digest"])):
        raise ValueError("Direct receipt mismatch.")
    if data["paymentStatus"] != "SUCCESS":
        return data["paymentStatus"]
    payref = data["papiPaymentReference"]
    if callback is not None and (
            callback["merchantPaymentReference"] != ref or callback["paymentStatus"] != "SUCCESS"
            or callback["paymentMethod"] != method or callback["currency"] != "MGA"
            or callback["paymentReference"] != payref or normalize_mga(callback["amount"]) != 300
            or not 0 <= normalize_mga(callback["fee"]) <= 300
            or not hmac.compare_digest(_digest(callback["notificationToken"]), row["notification_digest"])):
        raise ValueError("Notification mismatch.")
    with ledger._transaction() as db:
        current = db.execute("SELECT * FROM sandbox_orders WHERE reference=?", (ref,)).fetchone()
        if any(current[k] != row[k] for k in ("account_id","notification_digest","provider","amount_mga","request_key")):
            raise ValueError("Order changed.")
        ledger._settle_order(db, current, payref, stamp, month)
        if callback is not None:
            db.execute("""INSERT INTO sandbox_verified_callbacks(reference,received_at)
                VALUES (?,?) ON CONFLICT(reference) DO NOTHING""", (ref, stamp))
    return "SUCCESS"


def signed(ledger, reader, key, raw, signature, secret, now):
    if not verify_signature(raw, signature, secret, int(now.timestamp())):
        raise ValueError("Invalid signature.")
    event = strict_json(raw)
    ref = event["merchantPaymentReference"]
    if not REFERENCE.fullmatch(ref) or event.get("paymentStatus") != "SUCCESS":
        raise ValueError("Invalid notification.")
    if confirm(ledger, reader, key, ref, now, event) != "SUCCESS":
        raise ValueError("Not settled.")


async def run(ledger, reader, key, status, *, initiate_new=False):
    pending = {}
    for method in TEST_CASES:
        try:
            if not initiate_new:
                raise ValueError("Read-only verification.")
            pending[method] = await asyncio.to_thread(initiate, ledger, reader, key, method,
                                                       datetime.now(timezone.utc))
        except Exception:
            status[method] = "blocked"
            # Only pick up an existing, durably claimed attempt.
            with ledger._transaction() as db:
                old = db.execute("""SELECT o.reference FROM sandbox_orders o
                  JOIN sandbox_checkout_attempts a ON a.reference=o.reference
                  WHERE o.request_key=? AND o.account_id=?""", (RUN, actor(method))).fetchone()
            if old:
                pending[method] = old[0]
    for delay in (3, 12, 40):
        if not pending:
            break
        await asyncio.sleep(delay)
        for method, ref in list(pending.items()):
            try:
                status[method] = await asyncio.to_thread(confirm, ledger, reader, key, ref,
                                                          datetime.now(timezone.utc))
                if status[method] != "PENDING":
                    del pending[method]
            except NoAttempt:
                status[method] = "not_found"
                del pending[method]
            except Exception:
                status[method] = "unverified"
