"""Private browser-side client. No Docker socket, local execution or user-supplied URL."""
from __future__ import annotations

import json
import os
import re
import time
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from private_workspace import text_content

MAX_SOURCE = 16 * 1024
MAX_REPLY = 128 * 1024
TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}\Z", re.ASCII)
_SLOT = BoundedSemaphore(1)


def _configuration():
    if os.environ.get("NANOU_PRIVATE_WORKER_ENABLED") != "true":
        return "disabled", None
    endpoint = os.environ.get("NANOU_PRIVATE_WORKER_ENDPOINT", "")
    token = os.environ.get("NANOU_PRIVATE_WORKER_AUTH_TOKEN", "")
    try:
        parsed = urlsplit(endpoint)
        valid = (endpoint.isascii() and not any(c.isspace() or ord(c) < 32 for c in endpoint)
                 and parsed.scheme == "https" and parsed.hostname
                 and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment
                 and parsed.path == "/v1/execute" and parsed.port in (None, 443)
                 and TOKEN.fullmatch(token)
                 and token not in (os.environ.get("NANOU_AGENT_API_KEY"),
                                   os.environ.get("NANOU_PRIVATE_MCP_TOKEN")))
    except ValueError:
        valid = False
    if not valid:
        return "configuration_invalid", None
    return "configured_unverified", (endpoint, token)


def worker_status(probe=False):
    status, config = _configuration()
    if type(probe) is not bool:
        status = "invalid_probe"
    elif probe and config is not None:
        if not _SLOT.acquire(blocking=False):
            return {"status": "gateway_busy", "execution_available": False}
        try:
            code, reply = _probe(*config)
            if code in (401, 403):
                status = "gateway_denied"
            elif code != 200:
                status = "gateway_unavailable"
            elif reply == {"status": "gateway_authenticated", "protocol": "nanou-reviewed-worker-v1"}:
                status = "gateway_authenticated"
            else:
                status = "gateway_response_invalid"
        except Exception:
            # Never expose endpoint, credentials, remote body or exception text.
            status = "gateway_unverified"
        finally:
            _SLOT.release()
    # Even a valid authenticated response is not proof of Docker execution.
    return {"status": status, "execution_available": False}


def _probe(endpoint, token):
    import httpx
    # Only the already validated operator-configured origin is contacted.
    if not endpoint.endswith("/v1/execute"):
        raise ValueError("Invalid worker endpoint.")
    status_url = endpoint[:-len("/v1/execute")] + "/v1/status"
    deadline = time.monotonic() + 8
    with httpx.Client(verify=True, follow_redirects=False, trust_env=False,
                      timeout=httpx.Timeout(5.0, connect=3.0)) as client:
        with client.stream("GET", status_url,
                           headers={"Authorization": "Bearer " + token,
                                    "Accept": "application/json",
                                    "Accept-Encoding": "identity"}) as response:
            if response.status_code != 200:
                return response.status_code, None
            if (response.headers.get("content-type", "").split(";")[0].strip() != "application/json"
                    or response.headers.get("content-encoding", "identity").lower() != "identity"):
                raise ValueError("Unexpected worker status response.")
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=1024):
                if time.monotonic() > deadline or len(body) + len(chunk) > 4096:
                    raise ValueError("Worker status response exceeded bound.")
                body.extend(chunk)
            return 200, json.loads(body)


def _post(endpoint, token, payload):
    import httpx
    deadline = time.monotonic() + 45
    with httpx.Client(verify=True, follow_redirects=False, trust_env=False,
                      timeout=httpx.Timeout(40.0, connect=5.0)) as client:
        with client.stream("POST", endpoint,
                           headers={"Authorization": "Bearer " + token,
                                    "Accept": "application/json",
                                    "Accept-Encoding": "identity"},
                           json=payload) as response:
            if response.status_code != 200:
                return response.status_code, None
            if response.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                raise ValueError("Unexpected worker response.")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError("Unexpected worker encoding.")
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=4096):
                if time.monotonic() > deadline or len(body) + len(chunk) > MAX_REPLY:
                    raise ValueError("Worker response exceeded bound.")
                body.extend(chunk)
            return 200, json.loads(body)


def _validate_reply(value):
    if not isinstance(value, dict) or set(value) != {"status", "output", "exit_code", "cleanup_verified"}:
        raise ValueError("Invalid worker response.")
    state, output, code, clean = (value["status"], value["output"], value["exit_code"], value["cleanup_verified"])
    if (state not in ("completed", "failed", "timeout", "output_limit", "unavailable", "cleanup_unverified")
            or not isinstance(output, str) or len(output) > MAX_SOURCE
            or (code is not None and type(code) is not int)
            or type(clean) is not bool
            or clean != (state != "cleanup_unverified")
            or (state == "completed" and (code != 0 or not clean))):
        raise ValueError("Invalid worker result.")
    return value


def worker_execute(source, timeout_seconds=10):
    state, config = _configuration()
    if config is None:
        return {"error": "Private worker unavailable: " + state}
    try:
        if not isinstance(source, str) or not 1 <= len(source) <= MAX_SOURCE:
            raise ValueError
        data = source.encode("utf-8")
        if len(data) > MAX_SOURCE or type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 20:
            raise ValueError
        text_content(data)
    except (ValueError, UnicodeError):
        return {"error": "Use bounded non-confidential UTF-8 Python source and a 1-20 second timeout."}
    if not _SLOT.acquire(blocking=False):
        return {"error": "Private worker busy."}
    try:
        status, reply = _post(*config, {"source": source, "timeout_seconds": timeout_seconds})
        if status == 403:
            return {"error": "Worker rejected source not approved by the operator."}
        if status != 200:
            return {"error": "Private worker request denied or unavailable."}
        return _validate_reply(reply)
    except Exception:
        # Never include the endpoint, auth header, raw response or source in errors.
        return {"error": "Private worker communication or result validation failed."}
    finally:
        _SLOT.release()
