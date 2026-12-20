"""Separate NBSBX hosted payments backend. Never loaded by Preview or MCP.

The caller supplies a verified web session resolver, the approved commercial
offer, and credentials from the dedicated live service. No defaults or startup
network calls. The browser supplies neither a price nor an account identifier.
"""
import asyncio
import hashlib
import hmac
import re
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from papi_sandbox_readback import PAPI_LINKS, MAX_RESPONSE_BYTES, normalize_mga, strict_json
from papi_sandbox_signature import verify_signature, MAX_CALLBACK_BYTES
from tenant_policy import TenantContext

REF = re.compile(r"NL-[a-f0-9]{32}")
FORM = re.compile(r"https://payment-form[.]papi[.]mg/(?i:nbsbx)/payments/"
                  r"[a-zA-Z0-9_-]+[.][a-zA-Z0-9_-]+[.][a-zA-Z0-9_-]+(?:[?]lang=(?:fr|en))?")
METHODS = ("MVOLA", "AIRTEL_MONEY", "ORANGE_MONEY", "BRED")


class MissingLink(RuntimeError):
    """Authenticated status lookup returned the provider's documented 404."""


class RejectedOrder(RuntimeError):
    """The provider refused the creation request before a link was made."""


def require(condition):
    if not condition:
        raise ValueError("Invalid payment data.")


def canonical(value):
    require(isinstance(value, str) and len(value) == 36 and str(UUID(value)) == value)
    return value


def digest(data):
    return hashlib.sha256(canonical(data.get("notificationToken")).encode("ascii")).digest()


def validate_dsn(dsn):
    config = conninfo_to_dict(dsn)
    require(config.get("dbname") == "nanou_browser_billing_live"
            and config.get("user") == "nanou_billing_runtime"
            and config.get("sslmode") == "verify-full"
            and config.get("channel_binding") == "require"
            and re.fullmatch(r"[a-z0-9.-]+", config.get("host", ""))
            and not ({"service", "options", "hostaddr"} & config.keys()))


class Payments:
    def __init__(self, *, dsn, key, signing, origin, amount, days, contact, approved):
        require(approved is True and type(amount) is int and 300 <= amount <= 10**8
                and type(days) is int and 1 <= days <= 366)
        require(isinstance(origin, str) and re.fullmatch(
            r"https://(?:[a-z0-9][a-z0-9-]{0,61}[a-z0-9]?[.])+[a-z]{2,63}", origin)
            and not any(x in origin for x in ("sandbox", "preview", "preprod")))
        require(isinstance(contact, str) and len(contact) <= 254
                and re.fullmatch(r"[A-Za-z0-9._+-]+@[a-zA-Z0-9.-]+[.][a-zA-Z]{2,63}", contact))
        require(isinstance(key, str) and re.fullmatch(r"[!-~]{1,1024}", key)
                and isinstance(signing, str) and re.fullmatch(r"pwhsec_[a-f0-9]{64}", signing))
        validate_dsn(dsn)
        self._dsn, self._key, self._signing = dsn, key, signing
        self.origin, self.contact, self.amount, self.days = origin, contact, amount, days

    def db(self):
        return psycopg.connect(self._dsn, row_factory=dict_row, connect_timeout=5,
                               options="-c statement_timeout=5000 -c lock_timeout=3000 -c timezone=UTC")

    def provider(self, ref, payload=None):
        require(isinstance(ref, str) and REF.fullmatch(ref))
        method, url = ("GET", PAPI_LINKS + ref) if payload is None else ("POST", PAPI_LINKS.rstrip("/"))
        with httpx.Client(timeout=6, trust_env=False, follow_redirects=False) as http:
            with http.stream(method, url, json=payload, headers={
                    "Token": self._key, "Accept": "application/json", "Accept-Encoding": "identity"}) as res:
                if (res.status_code not in (200, 400, 404)
                        or res.headers.get("content-encoding", "identity") != "identity"
                        or res.headers.get("content-type", "").split(";")[0].lower() != "application/json"):
                    raise RuntimeError("Provider unavailable.")
                buf = bytearray()
                for chunk in res.iter_raw(4096):
                    require(len(buf) + len(chunk) <= MAX_RESPONSE_BYTES)
                    buf.extend(chunk)
        obj = strict_json(bytes(buf))
        require(isinstance(obj, dict))
        if res.status_code != 200:
            code = obj["error"].get("code") if isinstance(obj.get("error"),dict) else None
            if method == "GET" and res.status_code == 404 and code == "CORE_404":
                raise MissingLink()
            if method == "POST" and res.status_code == 400 and code:
                raise RejectedOrder()
            raise RuntimeError("Unable to establish provider status.")
        require(isinstance(obj.get("data"), dict))
        return obj["data"]

    def checkout(self, actor, request_key, customer):
        require(type(actor) is TenantContext and isinstance(customer, str)
                and 1 <= len(customer.strip()) <= 100 and customer.isprintable())
        key = canonical(request_key)
        # Commit before contacting Papi. An uncertain result can only trigger GET.
        with self.db() as db:
            order = db.execute("""INSERT INTO nanou_billing.orders
                (reference,account,request_key,amount,days) VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING RETURNING reference""",
                ("NL-" + uuid4().hex, actor.account, key, self.amount, self.days)).fetchone()
            if not order:
                return {"status": "already_requested"}
        ref = order["reference"]
        notice = self.origin + "/billing/papi/notify"
        try:
            issued = self.provider(ref, dict(reference=ref, amount=self.amount,
                currency="MGA", displayCurrency="MGA", clientName=customer.strip(),
                description=f"Nanou Browser PRO - {self.days} jours", notificationUrl=notice,
                validDuration=1))
        except RejectedOrder:
            with self.db() as db:
                db.execute("""UPDATE nanou_billing.orders SET closed_at=now()
                            WHERE reference=%s AND account=%s AND binding IS NULL AND paid_at IS NULL""",
                           (ref, actor.account))
            raise ValueError("Creation rejected.") from None
        link = issued.get("paymentLink")
        require(issued.get("paymentReference") == ref and issued.get("notificationUrl") == notice
                and issued.get("currency") == issued.get("displayCurrency") == "MGA"
                and normalize_mga(issued.get("amount")) == self.amount
                and isinstance(link, str) and len(link) <= 4096 and FORM.fullmatch(link))
        binding = digest(issued)
        # The create response alone cannot establish the shop mode.
        seen = self.provider(ref)
        self.check(seen, ref, self.amount, binding)
        require(seen.get("linkStatus") == "ACTIVE" and seen.get("paymentStatus") is None
                and seen.get("paymentLink") == link)
        with self.db() as db:
            require(db.execute("""UPDATE nanou_billing.orders SET binding=%s
                WHERE reference=%s AND account=%s AND binding IS NULL""",
                (binding, ref, actor.account)).rowcount == 1)
        return {"status": "ready", "reference": ref, "url": link}

    @staticmethod
    def check(data, ref, amount, binding):
        require(data.get("isTestMode") is False and data.get("merchantPaymentReference") == ref
                and data.get("currency") == "MGA" and normalize_mga(data.get("amount")) == amount
                and hmac.compare_digest(binding, digest(data)))

    def receive(self, raw, signature):
        require(verify_signature(raw, signature, self._signing, int(time.time())))
        cb = strict_json(raw)
        require(isinstance(cb, dict) and cb.get("paymentStatus") == "SUCCESS"
                and cb.get("isTestMode", False) is False)
        return self.reconcile(cb.get("merchantPaymentReference"), callback=cb)

    def reconcile(self, ref, *, actor=None, callback=None):
        require(isinstance(ref, str) and REF.fullmatch(ref))
        require((type(actor) is TenantContext and callback is None)
                or (actor is None and isinstance(callback, dict)))
        with self.db() as db:
            order = db.execute("""SELECT account, amount, days, binding, paid_at, closed_at FROM nanou_billing.orders
                WHERE reference=%s""", (ref,)).fetchone()
        require(order and (actor is None or order["account"] == actor.account))
        if actor is not None and order["paid_at"]:
            return {"status":"paid"}
        amount = order["amount"]
        if callback is not None:
            if not order["binding"]:
                raise RuntimeError("Not bound yet.")
            require(callback.get("currency") == "MGA" and normalize_mga(callback.get("amount")) == amount
                    and normalize_mga(callback.get("fee")) <= amount
                    and hmac.compare_digest(digest(callback), order["binding"]))
        try:
            status = self.provider(ref)
        except MissingLink:
            if actor is None or order["binding"] is not None:
                raise
            # Never discard a bound order on a 404. For an ambiguous POST,
            # wait past our one-hour validity plus a five-minute safety margin.
            with self.db() as db:
                n = db.execute("""UPDATE nanou_billing.orders SET closed_at=now()
                    WHERE reference=%s AND account=%s AND paid_at IS NULL AND binding IS NULL
                    AND created_at < now() - interval '65 minutes'""", (ref, actor.account)).rowcount
            return {"status":"closed" if n else "unconfirmed"}
        binding = order["binding"] or digest(status)
        self.check(status, ref, amount, binding)
        if status.get("linkStatus") != "PAID" or status.get("paymentStatus") != "SUCCESS":
            if callback is not None:
                raise RuntimeError("Not confirmed yet.")
            link_state, attempt = status.get("linkStatus"), status.get("paymentStatus")
            if attempt not in (None, "FAILED") or "paymentStatus" not in status:
                return {"status": "unconfirmed"}
            if link_state in ("EXPIRED", "DISABLED"):
                with self.db() as db:
                    db.execute("""UPDATE nanou_billing.orders SET closed_at=coalesce(closed_at,now())
                        WHERE reference=%s AND account=%s AND paid_at IS NULL""", (ref, actor.account))
                return {"status": "closed"}
            # Both a dropped POST response and a dropped redirect after binding
            # can be recovered with the same authenticated GET, never a new POST.
            if link_state == "ACTIVE" and not order["closed_at"]:
                link = status.get("paymentLink")
                require(isinstance(link, str) and len(link) <= 4096 and FORM.fullmatch(link))
                with self.db() as db:
                    require(db.execute("""UPDATE nanou_billing.orders SET binding=%s
                        WHERE reference=%s AND account=%s AND (binding IS NULL OR binding=%s)
                        AND paid_at IS NULL AND closed_at IS NULL""",
                        (binding, ref, actor.account, binding)).rowcount == 1)
                return {"status": "ready", "reference": ref, "url": link}
            return {"status": "unconfirmed"}
        require(order["binding"] is not None)
        method, payment = status.get("paymentMethod"), canonical(status.get("papiPaymentReference"))
        require(method in METHODS)
        if callback is not None:
            require(callback.get("paymentReference") == payment and callback.get("paymentMethod") == method)
        with self.db() as db:
            row = db.execute("""SELECT payment_id, method, binding FROM nanou_billing.orders
                WHERE reference=%s FOR UPDATE""", (ref,)).fetchone()
            require(row and row["binding"] == order["binding"])
            if row["payment_id"] is None:
                db.execute("""UPDATE nanou_billing.orders SET payment_id=%s,method=%s,paid_at=now()
                    WHERE reference=%s""", (payment, method, ref))
                db.execute("""INSERT INTO nanou_billing.grants(account, valid_until)
                    VALUES (%s,now()+make_interval(days=>%s)) ON CONFLICT(account) DO UPDATE
                    SET valid_until=GREATEST(nanou_billing.grants.valid_until, now())+make_interval(days=>%s)""",
                    (order["account"], order["days"], order["days"]))
            else:
                require(str(row["payment_id"]) == payment and row["method"] == method)
            if callback is not None:
                db.execute("""UPDATE nanou_billing.orders SET signed_at=coalesce(signed_at,now())
                           WHERE reference=%s""", (ref,))
        return {"status": "paid"}

    def account(self, actor):
        require(type(actor) is TenantContext)
        with self.db() as db:
            grant = db.execute("""SELECT valid_until FROM nanou_billing.grants
                WHERE account=%s AND valid_until>now()""", (actor.account,)).fetchone()
            items = db.execute("""SELECT reference,amount,days,method,paid_at IS NOT NULL AS paid,
                closed_at IS NOT NULL AS closed, created_at, paid_at,
                binding IS NOT NULL AS linked FROM nanou_billing.orders
                WHERE account=%s ORDER BY created_at DESC LIMIT 25""", (actor.account,)).fetchall()
        for row in items:
            row["created_at"] = row["created_at"].isoformat()
            row["paid_at"] = row["paid_at"].isoformat() if row["paid_at"] else None
        return dict(merchant="Nanou", contact=self.contact, amount_mga=self.amount, days=self.days,
                    pro_until=grant["valid_until"].isoformat() if grant else None, orders=items)

    def offer_id(self, actor):
        # Stops an old confirmation on a shared device being applied to a new
        # login. This value never authenticates a user or selects an account.
        require(type(actor) is TenantContext)
        label = f"nanou-offer/v1/{actor.account}/{self.amount}/{self.days}"
        return hashlib.sha256(label.encode()).hexdigest()


def billing_app(payments, resolve):
    """Mount ONLY on the external commercial website. resolve must authenticate
    the current user and return (TenantContext, verified customer name).
    This factory intentionally has no anonymous checkout or automatic renewal.
    """
    require(type(payments) is Payments and callable(resolve))

    def reply(obj, code=200):
        return JSONResponse(obj, status_code=code, headers={"Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"})

    async def handle(request):
        action = request.path_params["action"]
        try:
            require(len(request.headers.getlist("content-type")) == 1
                    and request.headers["content-type"].split(";")[0].strip().lower() == "application/json"
                    and "content-encoding" not in request.headers and not request.url.query)
            sig = request.headers.getlist("x-papi-signature")
            if action != "notify":
                require(request.headers.getlist("origin") == [payments.origin])
                principal = await resolve(request)
                if not principal or type(principal[0]) is not TenantContext:
                    return reply({"error": "login"}, 401)
                actor, customer = principal
            else:
                require(len(sig) == 1)
            body = bytearray()
            async with asyncio.timeout(8):
                async for chunk in request.stream():
                    require(len(body) + len(chunk) <= MAX_CALLBACK_BYTES)
                    body.extend(chunk)
            if action == "notify":
                await asyncio.to_thread(payments.receive, bytes(body), sig[0])
                return reply({"ok": True})
            data = strict_json(bytes(body))
            require(isinstance(data, dict))
            if action == "account" and not data:
                info = await asyncio.to_thread(payments.account, actor)
                return reply(dict(info, offer_id=payments.offer_id(actor)))
            if action == "checkout":
                require(set(data) == {"request", "confirm", "amount_mga", "days", "offer_id"}
                        and data["offer_id"] == payments.offer_id(actor)
                        and data["confirm"] is True and type(data["amount_mga"]) is int
                        and data["amount_mga"] == payments.amount and type(data["days"]) is int
                        and data["days"] == payments.days)
                result = await asyncio.to_thread(payments.checkout, actor, data["request"], customer)
                return reply(result, 200 if result["status"] == "ready" else 409)
            if action == "verify" and set(data) == {"reference"}:
                return reply(await asyncio.to_thread(payments.reconcile, data["reference"], actor=actor))
            raise ValueError()
        except ValueError:
            return reply({"error": "invalid"}, 400)
        except Exception:
            # Never return provider payloads, redirect URLs, database or session errors.
            return reply({"error": "review_required"}, 503)
    root = Path(__file__).with_name("live_billing")
    assets = {"/billing/": ("text/html", (root / "index.html").read_bytes()),
              "/billing/account.js": ("text/javascript", (root / "account.js").read_bytes()),
              "/billing/account.css": ("text/css", (root / "account.css").read_bytes())}

    async def portal(request):
        kind, content = assets[request.scope["path"]]
        if kind == "text/html":
            try:
                user = await resolve(request)
                if not user or type(user[0]) is not TenantContext:
                    return reply({"error":"login"}, 401)
            except Exception:
                return reply({"error":"login"}, 401)
        return Response(content, media_type=kind, headers={
            "Cache-Control":"private, no-store", "Referrer-Policy":"strict-origin",
            "X-Content-Type-Options":"nosniff", "Cross-Origin-Opener-Policy":"same-origin",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"})

    return Starlette(routes=[Route(url, portal, methods=["GET"]) for url in assets]
                     + [Route("/billing/papi/{action}", handle, methods=["POST"])])
