"""Optional verified-tenant bridge to a fixed cloud sandbox gateway.

No Cloudflare API token, user-provided destination, prompt, URL, HTML or
provider credential. The gateway reserves durable credits before dispatch.
This client never retries an ambiguous provider request.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from public_runtime import PRINCIPAL
from tenant_policy import TenantContext, _resource

TOOLS = frozenset({"cloud_ai_probe", "cloud_browser_probe", "cloud_workflow_start",
                   "cloud_workflow_status"})
OPERATIONS = {"cloud_ai_probe": "ai", "cloud_browser_probe": "browser",
              "cloud_workflow_start": "workflow", "cloud_workflow_status": "workflow_status"}
STATES = frozenset({"queued","running","paused","errored","terminated","complete",
                    "waiting","waitingForPause","unknown"})
MAX_RESPONSE = 8192


class CloudSandboxClient:
    def __init__(self, origin, secret, *, transport=None):
        p = urlsplit(origin)
        if (p.scheme != "https" or not p.hostname or p.netloc != p.hostname
                or p.path or p.query or p.fragment or origin != "https://" + p.hostname
                or not re.fullmatch(r"[a-z0-9][a-z0-9.-]+[a-z0-9]", p.hostname)
                or "." not in p.hostname):
            raise ValueError("Use a dedicated exact HTTPS gateway origin.")
        if not isinstance(secret, str) or not re.fullmatch(r"[a-f0-9]{64}", secret):
            raise ValueError("A separate host-managed gateway key is required.")
        self._url = origin + "/v1/probe"
        self._key = bytes.fromhex(secret)
        self._transport = transport

    async def invoke(self, tool, args):
        principal = PRINCIPAL.get()
        if not isinstance(principal, TenantContext) or tool not in TOOLS:
            return {"error": "Cloud sandbox unavailable."}
        expected = {"workflow_id"} if tool == "cloud_workflow_status" else set()
        if not isinstance(args, dict) or set(args) != expected:
            return {"error": "Invalid cloud probe arguments."}
        try:
            target = _resource(args["workflow_id"]) if expected else None
        except (ValueError, TypeError):
            return {"error": "Invalid workflow identifier."}
        rid = str(uuid4())
        operation = OPERATIONS[tool]
        body = json.dumps({"account": principal.account, "issued_at": int(time.time()),
                           "operation": operation, "request_id": rid, "target": target},
                          separators=(",", ":"), ensure_ascii=True).encode()
        headers = {"Content-Type": "application/json",
                   "X-Nanou-Signature": hmac.new(self._key, body, hashlib.sha256).hexdigest()}
        try:
            async with asyncio.timeout(35):
                async with httpx.AsyncClient(timeout=25, follow_redirects=False, trust_env=False,
                                             transport=self._transport) as client:
                    async with client.stream("POST", self._url, content=body, headers=headers) as r:
                        if r.status_code != 200:
                            if r.status_code == 429:
                                return {"error": "Cloud daily or monthly quota reached."}
                            return {"error": "Cloud operation unavailable; no automatic retry."}
                        if r.headers.get("content-type","").split(";")[0].strip() != "application/json":
                            raise ValueError("Invalid response.")
                        buf = bytearray()
                        async for chunk in r.aiter_bytes():
                            if len(buf) + len(chunk) > MAX_RESPONSE:
                                raise ValueError("Oversized response.")
                            buf.extend(chunk)
                        result = json.loads(buf)
            if (not isinstance(result, dict) or set(result) != {"request_id", "operation", "result"}
                    or result["request_id"] != rid or result["operation"] != operation):
                raise ValueError("Unbound response.")
            data = result["result"]
            if not isinstance(data, dict):
                raise ValueError("Invalid response.")
            if operation == "ai" and data == {"passed": True, "model": "@cf/meta/llama-3.1-8b-instruct-fast"}:
                return {"passed": True, "model": data["model"]}
            if operation == "browser" and (set(data) == {"passed","fixture","png_bytes"}
                    and data["passed"] is True and data["fixture"] == "nanou-cloud-sandbox"
                    and type(data["png_bytes"]) is int and 8 <= data["png_bytes"] <= 512*1024):
                return dict(data)
            if operation == "workflow" and data == {"accepted": True}:
                return {"accepted": True, "workflow_id": rid}
            if operation == "workflow_status" and set(data) == {"status"} and data["status"] in STATES:
                return {"workflow_id": target, "status": data["status"]}
            raise ValueError("Invalid result.")
        except Exception:
            # An accepted request may already be charged. Never echo response,
            # transport URL credentials, headers, or provider error details.
            return {"error": "Cloud operation unavailable; no automatic retry."}
