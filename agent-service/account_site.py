"""Independent, authenticated sandbox website. Mount only behind a trusted web login.

resolve_session is an async server-side session resolver. It must validate the
user session per request and map verified (issuer, subject) to TenantContext.
Never read identity from query parameters, JSON or proxy headers.
"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from papi_sandbox_checkout import MOBILE, PapiSandboxCheckout
from papi_sandbox_readback import strict_json
from sandbox_account import dashboard, receipt, request_help
from sepolia_receipts import quote, reconcile
from tenant_policy import TenantContext

STATIC = Path(__file__).with_name("account_ui")
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
           "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}


def website(ledger, resolve_session, origin, *, profiles=None, checkout=None, hosted_card=False,
            reserve=None, rpc=None, clock=lambda: datetime.now(timezone.utc)):
    url = urlsplit(origin)
    if (not url.hostname or origin != "https://" + url.hostname or not callable(resolve_session)
            or (checkout is not None and type(checkout) is not PapiSandboxCheckout)
            or type(hosted_card) is not bool or (hosted_card and checkout is None)
            or (reserve is None) != (rpc is None)):
        raise ValueError("Isolated HTTPS sandbox website required.")

    def answer(data, code=200):
        return JSONResponse(data, status_code=code, headers=HEADERS)

    def invoke(ctx, action, data):
        now = clock()
        if action == "state" and not data:
            out = dashboard(ledger, ctx, now)
            out.update(hosted_card=hosted_card, profiles=profiles.list_metadata(ctx) if profiles else [],
                       checkout_enabled=checkout is not None, testnet_enabled=reserve is not None,
                       sandbox_mga=ledger.pro_price_mga)
            return out
        if action in ("support", "erase", "refund") and set(data) == {"target"}:
            return {"requested": request_help(ledger, ctx, action, data["target"], now)}
        if action == "receipt" and set(data) == {"reference"}:
            return receipt(ledger, ctx, data["reference"])
        if action == "revoke" and profiles and set(data) == {"id","confirm"} and data["confirm"] is True:
            if profiles.revoke(ctx, data["id"]):
                return {"removed": True}
        if action == "checkout" and checkout and set(data) == {"request","provider"}:
            if str(UUID(data["request"])) != data["request"]:
                raise ValueError("Expected an idempotency key.")
            if data["provider"] == "BRED" and hosted_card:
                issued = checkout.create_hosted_card(ledger, ctx.account, data["request"], now)
            elif data["provider"] in MOBILE:
                issued = checkout.create(ledger, ctx.account, data["request"], data["provider"], now)
            else:
                raise ValueError("Unsupported payment method.")
            return {"hosted": issued["payment_url"], "reference": issued["reference"]}
        if action == "quote" and reserve and set(data) == {"asset"}:
            return quote(ledger, ctx, data["asset"], now, reserve=reserve)
        if action == "verify" and rpc and set(data) == {"invoice","txid"}:
            reconcile(ledger, ctx, data["invoice"], data["txid"], now, rpc=rpc)
            return {"verified_testnet": True}
        raise ValueError("Action unavailable.")

    async def endpoint(request):
        if (request.url.scheme != "https" or request.headers.getlist("host") != [url.hostname]
                or request.url.query):
            return answer({"error":"request"}, 400)
        if request.method == "POST" and (
                request.headers.getlist("origin") != [origin]
                or request.headers.getlist("content-type") != ["application/json"]
                or request.headers.getlist("x-nanou-web") != ["sandbox"]):
            return answer({"error":"origin"}, 403)
        try:
            ctx = await resolve_session(request)
        except Exception:
            ctx = None
        if not isinstance(ctx, TenantContext):
            return answer({"error":"login_required"}, 401)
        if request.method in ("GET", "HEAD"):
            asset = {"/":("index.html","text/html"), "/site.css":("site.css","text/css"),
                     "/site.js":("site.js","text/javascript")}.get(request.url.path)
            if not asset:
                return answer({"error":"missing"}, 404)
            return Response((STATIC/asset[0]).read_bytes(), media_type=asset[1], headers=HEADERS)
        try:
            body = bytearray()
            async with asyncio.timeout(6):
                async for block in request.stream():
                    if len(body)+len(block)>1024:
                        return answer({"error":"size"},413)
                    body.extend(block)
            data = strict_json(bytes(body))
            if not isinstance(data, dict):
                raise ValueError()
            return answer(await asyncio.to_thread(invoke,ctx,request.path_params["action"],data))
        except (TypeError, ValueError, AttributeError):
            return answer({"error":"refused"}, 400)
        except Exception:
            return answer({"error":"unavailable"}, 503)

    return Starlette(routes=[Route("/",endpoint), Route("/site.css",endpoint), Route("/site.js",endpoint),
                             Route("/api/{action}",endpoint,methods=["POST"])])
