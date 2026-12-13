"""Fail-closed admission preflight; never executes code in the browser process."""
import os
from urllib.parse import urlsplit


def worker_status():
    if os.environ.get("NANOU_PRIVATE_WORKER_ENABLED") != "true":
        return {"status": "disabled", "execution_available": False}
    try:
        endpoint = urlsplit(os.environ.get("NANOU_PRIVATE_WORKER_ENDPOINT", ""))
        valid = (endpoint.scheme == "https" and endpoint.hostname and
                 not endpoint.username and not endpoint.password and
                 not endpoint.query and not endpoint.fragment and
                 endpoint.path == "/v1/execute" and endpoint.port in (None, 443))
    except ValueError:
        valid = False
    if not valid:
        return {"status": "configuration_invalid", "execution_available": False}
    return {"status": "security_review_required", "execution_available": False}
