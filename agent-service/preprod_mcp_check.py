"""Offline MCP transport check for the QA worker. No routes or external IdP."""
import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import jwt
from commercial_store import account_id
from cryptography.hazmat.primitives.asymmetric import ec
from public_mcp import create_public_mcp_app
from public_oauth import PublicOAuthSettings, PublicOAuthVerifier
from public_runtime import PUBLIC_TOOLS

BASE = "https://browser.fixture.invalid"
ISSUER = "https://fixture.invalid/"
SETTINGS = PublicOAuthSettings(
    issuer=ISSUER, jwks_url=ISSUER + "jwks", resource=BASE + "/mcp",
    client_id="offline-sandbox-check", scope="nanou:qa",
    user_access_claim=BASE + "/claims/user", request_offline_access=True,
)


def _require(ok):
    if not ok:
        raise RuntimeError("MCP fixture check failed.")


class _LostReply(httpx.ReadError):
    pass


class _DropCreateReply(httpx.ASGITransport):
    """Model a broken client connection after the server has committed work."""

    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        if json.loads(request.content)["method"] == "tools/call":
            await response.aclose()
            _require(response.status_code == 200)
            raise _LostReply("Fixture reply dropped.")
        return response


@asynccontextmanager
async def fixture_mcp(gate, pool_factory):
    # In-process only. A per-run signing key and fixed, reserved origins keep
    # this verifier separate from every deployed OAuth resource.
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="offline", use="sig", alg="ES256")

    class _LocalVerifier(PublicOAuthVerifier):
        async def _fetch_jwks(self):
            return {"keys": [jwk]}

    def identity(subject, *, expired=False, renewed=False):
        now = int(time.time()) - (600 if expired else 0)
        claims = {"iss": ISSUER, "aud": SETTINGS.resource, "sub": subject,
                  "scope": SETTINGS.scope, "iat": now, "exp": now + 300,
                  "client_id": SETTINGS.client_id, SETTINGS.user_access_claim: True,
                  "jti": str(uuid4()), "gty": "refresh_token" if renewed else "authorization_code"}
        return jwt.encode(claims, key, algorithm="ES256", headers={"kid": "offline"})

    app, _, runtime = create_public_mcp_app(_LocalVerifier(SETTINGS), gate, pool_factory)

    def client(drop=False):
        transport = _DropCreateReply if drop else httpx.ASGITransport
        return httpx.AsyncClient(transport=transport(app=app), base_url=BASE, trust_env=False)

    async def rpc(c, credential, method, params=None, *, expected=200):
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-03-26"}
        if credential:
            headers["Authorization"] = "Bearer " + credential
        response = await c.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
        _require(response.status_code == expected)
        if expected == 401:
            _require("offline_access" in response.headers.get("WWW-Authenticate", ""))
            return None
        return response.json()["result"]

    async def tool(c, credential, name, **arguments):
        result = await rpc(c, credential, "tools/call", {"name": name, "arguments": arguments})
        _require(not result.get("isError"))
        return result["structuredContent"] if "structuredContent" in result else json.loads(
            result["content"][0]["text"])

    async def open_session(subject, site, drop):
        initial = identity(subject)
        async with client(drop=drop) as c:
            info = await rpc(c, initial, "initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "local-check", "version": "1"}})
            _require(info["serverInfo"]["name"] == "Nanou Browser Public Sandbox")
            try:
                created = await tool(c, initial, "browser_session_create", url=site)
            except _LostReply:
                _require(drop)
            else:
                _require(not drop)
                return created["session_id"]
        owner = account_id(ISSUER, subject)
        before = runtime._slots[owner].session_id
        renewed = identity(subject, renewed=True)
        async with client() as c:
            await rpc(c, None, "tools/list", expected=401)
            await rpc(c, identity(subject, expired=True), "tools/list", expected=401)
            names = {item["name"] for item in (await rpc(c, renewed, "tools/list"))["tools"]}
            _require(names == PUBLIC_TOOLS)
            restored = await tool(c, renewed, "browser_session_status")
            _require(restored == {"status": "connected", "session_id": before})
            other = await tool(c, identity("b"), "browser_session_status", session_id=before)
            _require("error" in other)
        _require(gate.ledger.usage(owner, datetime.now(UTC))["used"] == 1)
        return before

    async def resume_with_grant(sid):
        # A prepaid grant is created out of band by the isolated portal fixture.
        # This new client only exercises existing browser tools.
        owner = account_id(ISSUER, "a")
        current = datetime.now(UTC)
        before = gate.ledger.usage(owner, current)
        _require(before["plan"] == "pro" and before["remaining"] is None)
        _require(gate.ledger.usage(account_id(ISSUER, "b"), current)["plan"] == "free")
        async with client() as c:
            auth = identity("a", renewed=True)
            _require((await tool(c, auth, "browser_session_status"))["session_id"] == sid)
            page = await tool(c, auth, "browser_snapshot", session_id=sid)
            _require("Preproduction fixture" in page.get("text", ""))
        _require(gate.ledger.usage(owner, current)["used"] == before["used"] + 1)

    async def open_pair(site):
        pair = await asyncio.gather(open_session("a", site, True), open_session("b", site, False),
                                    return_exceptions=True)
        _require(all(isinstance(sid, str) and sid for sid in pair) and pair[0] != pair[1])
        return pair

    async with app.inner.router.lifespan_context(app.inner):
        yield runtime, open_pair, resume_with_grant
