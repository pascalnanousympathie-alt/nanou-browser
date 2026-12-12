"""Papi signature verification for the sandbox contract.
No HTTP routes, merchant credentials, or live payment operations here.
"""
import hashlib
import hmac
import re

MAX_CALLBACK_BYTES = 8192


def verify_signature(raw_body: bytes, header: str, secret: str, now_seconds: int) -> bool:
    if (
        not isinstance(raw_body, bytes) or not 1 <= len(raw_body) <= MAX_CALLBACK_BYTES
        or not isinstance(header, str) or not isinstance(secret, str)
        or not re.fullmatch(r"pwhsec_[a-f0-9]{64}", secret)
        or type(now_seconds) is not int
    ):
        return False
    match = re.fullmatch(r"t=(\d{10}),v1=([a-f0-9]{64})", header.strip(), re.ASCII)
    if not match or abs(now_seconds - int(match[1])) > 300:
        return False
    expected = hmac.new(secret.encode(), match[1].encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match[2])


def process_signed_callback(ledger, raw_body, header, secret, now, readback_provider):
    """Internal sandbox orchestration; the read-back callable is trusted server code.
    This does not initiate a payment, expose a webhook route or activate live Pro.
    """
    import json

    if not verify_signature(raw_body, header, secret, int(now.timestamp())):
        raise ValueError("Invalid or expired Papi signature.")

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Ambiguous callback JSON.")
            result[key] = value
        return result

    def reject_constant(_):
        raise ValueError("Invalid callback JSON constant.")

    try:
        callback = json.loads(raw_body.decode("utf-8"), object_pairs_hook=unique_keys,
                              parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("Invalid Papi callback JSON.") from None
    if not isinstance(callback, dict) or not isinstance(callback.get("merchantPaymentReference"), str):
        raise ValueError("Invalid Papi callback.")
    reference = callback["merchantPaymentReference"]
    if not re.fullmatch(r"NB-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", reference):
        raise ValueError("Invalid Nanou payment reference.")
    if callback.get("paymentStatus") != "SUCCESS":
        raise ValueError("Only successful sandbox settlements can activate test Pro.")
    # readback_provider must use a fixed authenticated Papi client, not a URL or
    # data supplied by a webhook, and must have its own time/size/redirect limits.
    return ledger.settle_verified_sandbox(callback, readback_provider(reference), now)
