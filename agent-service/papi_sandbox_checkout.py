"""Operator-only Papi Hosted Checkout candidate; never expose as a public MCP tool."""
import re
import hmac
from urllib.parse import urlsplit

import httpx

from papi_sandbox_readback import (
    PAPI_LINKS, MAX_RESPONSE_BYTES, PapiSandboxReadback, normalize_mga, strict_json,
)

MOBILE = frozenset({"MVOLA", "AIRTEL_MONEY", "ORANGE_MONEY"})
SHOP = re.compile(r"[A-Za-z0-9]{1,5}", re.ASCII)
JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", re.ASCII)


class PapiSandboxCheckout:
    """Requires operator-verified dedicated sandbox key and shop code.

    The local development ledger owns price, identity, reference and reservation.
    One POST per reference: ambiguous failures require operator reconciliation,
    never automatic creation of a second link. An optional verified, dedicated
    HTTPS sandbox receiver may be configured by the operator, never by a
    checkout caller. No customer PII or real payment is submitted.
    """
    def __init__(self, api_key, *, shop_code, sandbox_shop_verified=False,
                 notification_url=None, sandbox_callback_verified=False,
                 stable_callback_origin=None):
        if not isinstance(shop_code, str) or not SHOP.fullmatch(shop_code):
            raise ValueError("Invalid dedicated sandbox shop code.")
        self._reader = PapiSandboxReadback(api_key, sandbox_shop_verified=sandbox_shop_verified)
        self._api_key = api_key
        self._shop_code = shop_code
        self._notification_url = self._verified_callback(
            notification_url, sandbox_callback_verified, stable_callback_origin)

    @staticmethod
    def _verified_callback(url, verified, stable_origin=None):
        if url is None:
            if stable_origin is not None:
                raise ValueError("Stable callback URL required.")
            return None
        if verified is not True or not isinstance(url, str) or len(url) > 256:
            raise ValueError("Dedicated sandbox callback verification required.")
        if stable_origin is not None:
            # Explicit operator pin for a separately provisioned QA service.
            # No broad onrender.com allowlist or caller-supplied destination.
            if (not isinstance(stable_origin, str) or not re.fullmatch(
                    r"https://nanou-browser-papi-sandbox(?:-[a-z0-9]{1,20})?\.onrender\.com",
                    stable_origin, re.ASCII)
                    or url != stable_origin + "/sandbox/papi/notify"):
                raise ValueError("Invalid pinned stable sandbox callback.")
            return url
        # The temporary QA receiver is deliberately restricted to a dedicated
        # Cloudflare Quick Tunnel with the exact standalone webhook path.
        # No arbitrary host, credentials, query, fragment, port or path.
        if not re.fullmatch(
                r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com/sandbox/papi/notify",
                url, re.ASCII):
            raise ValueError("Invalid dedicated sandbox callback URL.")
        return url

    def _validate_url(self, link, provider):
        if not isinstance(link, str) or len(link) > 4096 or any(
                ord(c) <= 32 or ord(c) >= 127 for c in link):
            raise ValueError("Invalid sandbox checkout URL.")
        try:
            u = urlsplit(link)
            parts = u.path.split("/")
            good = (
                u.scheme == "https" and u.netloc == "payment-form.papi.mg"
                and not u.fragment and u.query in ("", "lang=fr", "lang=en")
                and len(parts) == 6 and parts[0] == ""
                and parts[1].lower() == self._shop_code.lower()
                and parts[2] == "payments" and JWT.fullmatch(parts[3])
                and parts[4:] == ["mobile", provider]
            )
        except ValueError:
            good = False
        if not good:
            raise ValueError("Invalid sandbox checkout URL.")

    def _post(self, order, *, probe=False):
        body = {
            "amount": order["amount_mga"], "currency": "MGA", "displayCurrency": "MGA",
            "reference": order["reference"], "provider": order["provider"],
            "clientName": "Nanou Sandbox QA", "description": "Nanou Browser sandbox checkout QA",
            "validDuration": 1, "testReason": "Internal sandbox verification",
            "paymentTester": "MERCHANT_DEV", "isTestMode": True,
        }
        if self._notification_url is not None:
            body["notificationUrl"] = self._notification_url
        try:
            with httpx.Client(timeout=httpx.Timeout(5.0, connect=3.0),
                              follow_redirects=False, trust_env=False) as client:
                with client.stream("POST", PAPI_LINKS.rstrip("/"), json=body,
                                   headers={"Token": self._api_key, "Accept": "application/json",
                                            "Accept-Encoding": "identity"}) as response:
                    if response.status_code != 200 or (
                        response.headers.get("content-type", "").split(";")[0].strip().lower()
                        != "application/json"
                    ) or response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ValueError("Refused checkout response.")
                    raw = bytearray()
                    for chunk in response.iter_raw(chunk_size=4096):
                        if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise ValueError("Checkout response too large.")
                        raw.extend(chunk)
            envelope = strict_json(bytes(raw))
            data = envelope.get("data") if isinstance(envelope, dict) else None
            if (not isinstance(data, dict)
                    or data.get("paymentReference") != order["reference"]
                    or normalize_mga(data.get("amount")) != order["amount_mga"]
                    or data.get("currency") != "MGA" or data.get("displayCurrency") != "MGA"):
                raise ValueError("Checkout quote mismatch.")
            if data.get("notificationUrl") != self._notification_url:
                raise ValueError("Checkout callback mismatch.")
            token = data.get("notificationToken")
            if not isinstance(token, str) or not 16 <= len(token) <= 128:
                raise ValueError("Invalid checkout token.")
            if data.get("isTestMode", True) is not True:
                raise ValueError("Non-test payment form refused.")
            if order["provider"] == "BRED":
                # A card form must stay on Papi. Never navigate to it here.
                link = data.get("paymentLink")
                if (not isinstance(link, str) or len(link)>4096
                        or not re.fullmatch(r"https://[A-Za-z0-9._/?=-]+", link)):
                    raise ValueError("Invalid BRED link.")
                url = urlsplit(link)
                parts = url.path.split("/")
                if (len(parts)<4 or not JWT.fullmatch(parts[3]) or
                        any(not re.fullmatch(r"[A-Za-z0-9_-]+", part) for part in parts[4:])):
                    raise ValueError("Unexpected BRED path.")
                if (url.scheme != "https" or url.netloc != "payment-form.papi.mg"
                        or not url.path.lower().startswith("/" + self._shop_code.lower() + "/payments/")
                        or url.fragment or url.query not in ("", "lang=fr", "lang=en")):
                    raise ValueError("Invalid hosted form.")
            else:
                self._validate_url(data.get("paymentLink"), order["provider"])
            return data["paymentLink"], token
        except (httpx.HTTPError, ValueError):
            raise ValueError("Sandbox checkout unavailable; reconcile by read-back.") from None

    def create(self, ledger, owner, request_key, provider, now):
        if not isinstance(provider, str) or provider not in MOBILE:
            raise ValueError("Unsupported sandbox mobile provider.")
        return self._issue(ledger, owner, request_key, provider, now, probe=False)

    def create_hosted_card(self, ledger, owner, request_key, now):
        """Explicit external site opt-in. No card details ever enter this API."""
        if not self._notification_url or not self._notification_url.startswith(
                "https://nanou-browser-papi-sandbox.onrender.com/"):
            raise ValueError("A pinned standalone callback is required.")
        return self._issue(ledger, owner, request_key, "BRED", now, probe=False)

    def probe_hosted_form(self, ledger, owner, request_key, provider, now):
        if provider not in MOBILE | {"BRED"}:
            raise ValueError("Unsupported form.")
        self._issue(ledger, owner, request_key, provider, now, probe=True)

    def _issue(self, ledger, owner, request_key, provider, now, *, probe):
        intent = ledger.create_intent(owner, request_key, provider, now)
        order = ledger.claim_sandbox_checkout(owner, intent["reference"], now)
        link, token = self._post(order, probe=True) if probe else self._post(order)
        # The POST response alone is not proof of a sandbox shop.
        readback = self._reader(order["reference"])
        rb_token = readback.get("notificationToken")
        if not isinstance(rb_token, str) or not hmac.compare_digest(token.encode(), rb_token.encode()):
            raise ValueError("Sandbox checkout token mismatch.")
        ledger.bind_sandbox_readback(owner, order["reference"], readback)
        if probe:
            return None
        # The token remains internal. Do not log the returned URL or share publicly.
        return {**order, "payment_url": link, "link_status": "ACTIVE"}
