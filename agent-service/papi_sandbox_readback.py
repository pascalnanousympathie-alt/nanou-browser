"""Read-only, opt-in Papi Hosted Checkout sandbox contract adapter.

No payment creation, callback HTTP route, credentials in source, or live entitlement.
Operator must independently verify the dedicated shop is a sandbox before use.
"""
import json
import re
from decimal import Decimal, InvalidOperation

import httpx

PAPI_LINKS = "https://app.papi.mg/engine/api/payment-links/"
MAX_RESPONSE_BYTES = 32768
REFERENCE = re.compile(r"NB-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", re.ASCII)
FIELDS = ("isTestMode", "merchantPaymentReference", "amount", "currency",
          "paymentMethod", "linkStatus", "paymentStatus", "papiPaymentReference", "notificationToken")


def strict_json(raw):
    def unique_keys(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError("Ambiguous Papi JSON.")
            data[key] = value
        return data

    def reject_constant(_):
        raise ValueError("Non-finite Papi JSON.")

    # Decimal preserves the exact wire value; float rounding is not acceptable.
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys,
                          parse_float=Decimal, parse_constant=reject_constant)
    except (InvalidOperation, OverflowError, RecursionError, UnicodeError, ValueError):
        raise ValueError("Invalid Papi JSON.") from None


def normalize_mga(value):
    if type(value) not in (int, Decimal):
        raise ValueError("Invalid MGA amount.")
    if isinstance(value, Decimal):
        if not value.is_finite() or not 0 <= value <= 10**8 or value != value.to_integral_value():
            raise ValueError("Invalid MGA amount.")
    elif not 0 <= value <= 10**8:
        raise ValueError("Invalid MGA amount.")
    return int(value)


class PapiReadbackUnavailable(ValueError):
    """Transient provider/transport failure, never evidence of payment."""


class PapiSandboxReadback:
    """Callable for the existing signed callback path; never construct from request data."""
    def __init__(self, api_key, *, sandbox_shop_verified=False):
        if sandbox_shop_verified is not True:
            raise ValueError("Dedicated sandbox shop verification required.")
        if (not isinstance(api_key, str) or not 1 <= len(api_key) <= 1024
                or any(not 33 <= ord(c) <= 126 for c in api_key)):
            raise ValueError("Invalid Papi sandbox API key.")
        self._api_key = api_key

    def __call__(self, reference):
        if not isinstance(reference, str) or not REFERENCE.fullmatch(reference):
            raise ValueError("Invalid Nanou payment reference.")
        try:
            with httpx.Client(timeout=httpx.Timeout(5.0, connect=3.0), follow_redirects=False,
                              trust_env=False) as client:
                with client.stream("GET", PAPI_LINKS + reference,
                                   headers={"Token": self._api_key, "Accept": "application/json",
                                            "Accept-Encoding": "identity"}) as response:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise PapiReadbackUnavailable("Papi sandbox read-back unavailable.")
                    if response.status_code != 200:
                        raise ValueError("Papi read-back refused.")
                    if response.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                        raise ValueError("Unexpected Papi content type.")
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ValueError("Unexpected Papi content encoding.")
                    body = bytearray()
                    for chunk in response.iter_raw(chunk_size=4096):
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise ValueError("Papi response too large.")
                        body.extend(chunk)
            envelope = strict_json(bytes(body))
        except (httpx.HTTPError, PapiReadbackUnavailable):
            raise PapiReadbackUnavailable("Papi sandbox read-back unavailable.") from None
        except ValueError:
            # Do not return provider bodies, headers, payment URLs or credential values.
            raise ValueError("Papi sandbox read-back unavailable.") from None
        data = envelope.get("data") if isinstance(envelope, dict) else None
        if (not isinstance(data, dict) or any(field not in data for field in FIELDS)
                or data["isTestMode"] is not True or data["merchantPaymentReference"] != reference
                or data["currency"] != "MGA"):
            raise ValueError("Papi sandbox read-back mismatch.")
        result = {field: data[field] for field in FIELDS}
        result["amount"] = normalize_mga(result["amount"])
        return result

    def reconcile(self, ledger, owner, reference, now):
        """Operator-only recovery for a claimed and bound offline sandbox order.

        No provider data supplied by the caller; always do the authenticated GET.
        Never expose this method as a tool or HTTP route. A recovery does not
        assert that Papi delivered a signed webhook or establish real entitlement.
        """
        return ledger._reconcile_authenticated_sandbox(
            owner, reference, self(reference), now
        )
