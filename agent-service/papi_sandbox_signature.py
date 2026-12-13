"""Papi signature verification for the sandbox contract.
No HTTP routes, merchant credentials, or live payment operations here.
"""
import hashlib
import hmac
import re

from papi_sandbox_readback import normalize_mga, strict_json

MAX_CALLBACK_BYTES = 8192


def verify_signature(raw_body: bytes, header: str, secret: str, now_seconds: int) -> bool:
    if (
        not isinstance(raw_body, bytes) or not 1 <= len(raw_body) <= MAX_CALLBACK_BYTES
        or not isinstance(header, str) or len(header) > 160 or not isinstance(secret, str)
        or not re.fullmatch(r"pwhsec_[a-f0-9]{64}", secret)
        or type(now_seconds) is not int
    ):
        return False
    match = re.fullmatch(r"t=(\d{10}),[ \t]*v1=([a-f0-9]{64})(?:,[ \t]*v1=([a-f0-9]{64}))?", header.strip(), re.ASCII)
    if not match or abs(now_seconds - int(match[1])) > 300:
        return False
    expected = hmac.new(secret.encode(), match[1].encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    # A rotation can carry the previous and current signature in either order.
    signatures = [value for value in match.groups()[1:] if value is not None]
    matches = [hmac.compare_digest(expected, value) for value in signatures]
    return any(matches)


def process_signed_callback(ledger, raw_body, header, secret, now, readback_provider):
    """Internal sandbox orchestration; the read-back callable is trusted server code.
    This does not initiate a payment, expose a webhook route or activate live Pro.
    """
    if not verify_signature(raw_body, header, secret, int(now.timestamp())):
        raise ValueError("Invalid or expired Papi signature.")

    try:
        callback = strict_json(raw_body)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("Invalid Papi callback JSON.") from None
    if not isinstance(callback, dict) or not isinstance(callback.get("merchantPaymentReference"), str):
        raise ValueError("Invalid Papi callback.")
    reference = callback["merchantPaymentReference"]
    if not re.fullmatch(r"NB-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", reference):
        raise ValueError("Invalid Nanou payment reference.")
    if callback.get("paymentStatus") != "SUCCESS":
        raise ValueError("Only successful sandbox settlements can activate test Pro.")
    # Papi's JSON amounts may be decimal representations of whole Ariary.
    # Normalize exactly, without truncating fractional amounts or accepting strings.
    callback = {**callback, "amount": normalize_mga(callback.get("amount")),
                "fee": normalize_mga(callback.get("fee"))}
    # readback_provider must use a fixed authenticated Papi client, not a URL or
    # data supplied by a webhook, and must have its own time/size/redirect limits.
    return ledger.settle_verified_sandbox(callback, readback_provider(reference), now)
