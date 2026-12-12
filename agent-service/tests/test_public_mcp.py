"""Real stateless MCP/ASGI transport with synthetic signed JWTs and fake pages.

No real identity-provider account, external browser, merchant or secret used.
"""
import asyncio
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from commercial_store import SandboxLedger, account_id
from oauth_resource import OAuthSettings, OAuthVerifier
from public_mcp import create_public_mcp_app
from public_oauth import PublicOAuthSettings, PublicOAuthVerifier
from public_runtime import PUBLIC_TOOLS, PRINCIPAL
from tenant_policy import SandboxTenantGate, TenantContext

CONFIG = PublicOAuthSettings(
    issuer="https://public-id.example.org/",
    jwks_url="https://public-id.example.org/jwks",
    resource="https://public-browser.example.org/mcp",
    client_id="test-public-chatgpt-client",
    scope="nanou:public-sandbox",
    user_access_claim="https://public-browser.example.org/claims/user_access",
)
OWNER_CONFIG = OAuthSettings(
    "https://owner-id.example.org/", "https://owner-id.example.org/jwks",
    "https://owner-browser.example.org/mcp", "owner-user",
    "test-owner-client", "nanou:owner",
)


@pytest.fixture(scope="module")
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update({"kid": "synthetic-public-key", "use": "sig", "alg": "RS256"})
    return private, public


def issue(keys, subject="user-a", **changes):
    now = int(time.time())
    claims = {
        "iss": CONFIG.issuer, "aud": CONFIG.resource, "sub": subject,
        "client_id": CONFIG.client_id, "scope": CONFIG.scope,
        CONFIG.user_access_claim: True, "iat": now, "exp": now + 300,
    }
    claims.update(changes)
    return jwt.encode(claims, keys[0], algorithm="RS256",
                      headers={"kid": "synthetic-public-key"})


@pytest.fixture
def verifier(keys):
    v = PublicOAuthVerifier(CONFIG)

    async def jwks():
        return {"keys": [keys[1]]}

    v._fetch_jwks = jwks
    return v


class FakePool:
    def __init__(self, instances):
        self.id = str(uuid4())
        self.url = None
        self.closed = False
        self.calls = []
        instances.append(self)

    async def create(self, url):
        self.url = url
        self.calls.append(("create", url))
        return SimpleNamespace(session_id=self.id)

    def _session(self, sid):
        assert sid == self.id and not self.closed

    async def status(self, sid):
        self._session(sid)
        self.calls.append(("status", sid))
        return {"session_id": sid, "url": self.url}

    async def navigate(self, sid, url):
        self._session(sid)
        self.calls.append(("navigate", url))
        self.url = url
        return {"session_id": sid, "url": url}

    async def snapshot(self, sid):
        self._session(sid)
        self.calls.append(("snapshot", sid))
        return {"text": self.url, "session_id": sid}

    async def form_controls(self, sid):
        self._session(sid)
        self.calls.append(("form_controls", sid))
        return {"controls": []}

    async def scroll(self, sid, direction, pixels):
        self._session(sid)
        self.calls.append(("scroll", direction, pixels))
        return {"scrolled": True}

    async def screenshot(self, sid):
        self._session(sid)
        self.calls.append(("screenshot", sid))
        return b"\x89PNG\r\n\x1a\nsynthetic"

    async def close_all(self):
        self.closed = True
        self.calls.append(("close_all",))


@pytest.fixture
def env(tmp_path, verifier):
    ledger = SandboxLedger(tmp_path / "sandbox.sqlite", pro_price_mga=25000)
    instances = []
    app, mcp, runtime = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), lambda: FakePool(instances),
        owner_settings=OWNER_CONFIG, max_accounts=2,
    )
    return SimpleNamespace(app=app, mcp=mcp, runtime=runtime, ledger=ledger, pools=instances)


def client(env):
    return TestClient(env.app, base_url="https://public-browser.example.org")


def rpc(c, token, method, params=None, *, extra=None, status=200):
    headers = {"Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-03-26"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if extra:
        headers.update(extra)
    r = c.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
    })
    assert r.status_code == status, r.text
    return r.json() if status == 200 else r


def call(c, token, name, **arguments):
    result = rpc(c, token, "tools/call", {"name": name, "arguments": arguments})["result"]
    assert not result.get("isError"), result
    if "structuredContent" in result:
        return result["structuredContent"]
    if result.get("content") and result["content"][0].get("type") == "text":
        return json.loads(result["content"][0]["text"])
    return result


def used(ledger, subject):
    return ledger.usage(account_id(CONFIG.issuer, subject), datetime.now(timezone.utc))["used"]


@pytest.mark.parametrize("changes", [
    {"iss": OWNER_CONFIG.issuer}, {"aud": OWNER_CONFIG.resource},
    {"aud": [CONFIG.resource, "other-resource"]}, {"scope": "openid"},
    {"client_id": OWNER_CONFIG.client_id}, {"azp": "other-client"},
    {CONFIG.user_access_claim: False}, {CONFIG.user_access_claim: "true"},
    {CONFIG.user_access_claim: None}, {"gty": "client-credentials"},
    {"sub": "machine@clients"}, {"sub": ""}, {"sub": "bad user"},
    {"exp": 100, "iat": 99},
])
def test_public_claim_validation(verifier, keys, changes):
    assert asyncio.run(verifier.authenticate(issue(keys, **changes))) is None


def test_public_principals_distinct_and_no_owner_fallback(verifier, keys):
    async def exercise():
        a = await verifier.authenticate(issue(keys, "user-a"))
        b = await verifier.authenticate(issue(keys, "user-b"))
        assert a.account == account_id(CONFIG.issuer, "user-a")
        assert a != b
        assert not await verifier.verify(issue(keys))
    asyncio.run(exercise())


def test_requires_separate_public_oauth_settings():
    with pytest.raises(ValueError):
        PublicOAuthSettings(CONFIG.issuer, CONFIG.jwks_url, CONFIG.resource,
                            CONFIG.client_id, CONFIG.scope, "https://wrong.example.org/claims/user")
    for field in ("issuer", "resource", "client_id"):
        from dataclasses import replace
        changed = replace(OWNER_CONFIG, **{field: getattr(CONFIG, field)},
                          **({"jwks_url": CONFIG.jwks_url} if field == "issuer" else {}))
        with pytest.raises(ValueError):
            CONFIG.require_separate_from_owner(changed)


def test_real_mcp_transport_requires_auth_and_exposes_only_sandbox_tools(env, keys):
    token = issue(keys)
    with client(env) as c:
        meta = c.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200 and meta.json() == CONFIG.metadata()
        unauthorized = rpc(c, None, "tools/list", status=401)
        assert CONFIG.metadata_url in unauthorized.headers["WWW-Authenticate"]
        rpc(c, "legacy-owner-bearer", "tools/list", status=401)
        rpc(c, issue(keys, **{CONFIG.user_access_claim: False}), "tools/list", status=401)
        rpc(c, token, "tools/list", extra={"Mcp-Session-Id": "foreign-session"}, status=400)
        for path in ("/api/credentials/authorize", "/api/agent/runs", "/healthz", "/"):
            assert c.post(path, headers={"Authorization": "Bearer " + token}).status_code == 404
        response = rpc(c, token, "initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "synthetic-test", "version": "1"},
        })
        assert response["result"]["serverInfo"]["name"] == "Nanou Browser Public Sandbox"
        names = {x["name"] for x in rpc(c, token, "tools/list")["result"]["tools"]}
        assert names == PUBLIC_TOOLS and len(names) == 8


def test_actual_tools_call_ownership_quota_and_request_principal(env, keys):
    a, b = issue(keys, "user-a"), issue(keys, "user-b")
    with client(env) as c:
        sa = call(c, a, "browser_session_create", url="https://example.com/a")["session_id"]
        sb = call(c, b, "browser_session_create", url="https://example.com/b")["session_id"]
        assert sa != sb and len(env.pools) == 2
        before = list(env.pools[0].calls)
        for name in ("browser_session_status", "browser_snapshot", "browser_form_controls",
                     "browser_session_close", "browser_navigate", "browser_scroll", "browser_screenshot"):
            kwargs = {"session_id": sa}
            if name == "browser_navigate":
                kwargs["url"] = "https://example.com/wrong"
            if name == "browser_scroll":
                kwargs.update(direction="down", pixels=100)
            assert "error" in call(c, b, name, **kwargs)
        assert env.pools[0].calls == before
        assert used(env.ledger, "user-a") == used(env.ledger, "user-b") == 1
        assert call(c, a, "browser_snapshot", session_id=sa)["text"].endswith("/a")
        assert call(c, b, "browser_snapshot", session_id=sb)["text"].endswith("/b")
        assert used(env.ledger, "user-a") == used(env.ledger, "user-b") == 2
        assert call(c, a, "browser_session_status", session_id=sa)["session_id"] == sa
        assert used(env.ledger, "user-a") == 2
        assert "error" in call(c, a, "browser_session_create", url="https://example.com/again")
        assert "error" in call(c, issue(keys, "third"), "browser_session_create", url="https://example.com/c")
        assert call(c, a, "browser_session_close", session_id=sa)["closed"]
        assert env.pools[0].closed and not env.pools[1].closed
        assert "error" in call(c, a, "browser_snapshot", session_id=sa)
        assert call(c, b, "browser_snapshot", session_id=sb)["text"].endswith("/b")
    assert env.pools[1].closed
    assert PRINCIPAL.get() is None


def test_quota_exhaustion_and_close_remain_available(env, keys):
    a = issue(keys)
    account = account_id(CONFIG.issuer, "user-a")
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        with env.ledger._transaction() as db:
            db.execute("UPDATE monthly_usage SET used=1000 WHERE account_id=? AND month=?", (account, month))
        before = list(env.pools[0].calls)
        assert "quota" in call(c, a, "browser_snapshot", session_id=sid)["error"].lower()
        assert env.pools[0].calls == before
        assert call(c, a, "browser_session_status", session_id=sid)["session_id"] == sid
        assert call(c, a, "browser_session_close", session_id=sid)["closed"]
        assert used(env.ledger, "user-a") == 1000


def test_no_context_no_execution_and_ledger_failure_closed(env, keys, monkeypatch):
    assert "error" in asyncio.run(env.runtime.invoke("browser_session_create", {"url": "https://example.com/"}))
    def broken(*args):
        raise RuntimeError("synthetic-secret-must-not-leak")
    monkeypatch.setattr(env.ledger, "consume", broken)
    with client(env) as c:
        result = call(c, issue(keys), "browser_session_create", url="https://example.com/")
        assert result == {"error": "Sandbox operation failed."}
        assert not env.pools


def test_expired_live_slot_cannot_be_reused(env, keys):
    a = issue(keys)
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        env.runtime._slots[account_id(CONFIG.issuer, "user-a")].last_used -= 2000
        assert "error" in call(c, a, "browser_session_status", session_id=sid)
        assert env.pools[0].closed
        new = call(c, a, "browser_session_create", url="https://example.com/new")["session_id"]
        assert new != sid


def test_sandbox_browser_adapter_origin_validation(monkeypatch):
    import public_browser_pool as adapter
    pool = adapter.PublicBrowserPool(frozenset({"https://example.com"}))
    async def public(url):
        return url
    monkeypatch.setattr(adapter, "_assert_public_url", public)
    assert asyncio.run(pool._approved_url("https://example.com/path")) == "https://example.com/path"
    for value in ("http://example.com", "https://other.example.com", "https://example.com.evil.org",
                  "https://user@example.com", "https://example.com:8443"):
        with pytest.raises(ValueError):
            asyncio.run(pool._approved_url(value))


def test_all_eight_public_tools_execute_over_mcp(env, keys):
    a = issue(keys)
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        assert call(c, a, "browser_session_status", session_id=sid)["url"] == "https://example.com/"
        assert call(c, a, "browser_navigate", session_id=sid, url="https://example.com/new")["url"].endswith("/new")
        assert call(c, a, "browser_snapshot", session_id=sid)["text"].endswith("/new")
        assert call(c, a, "browser_form_controls", session_id=sid)["controls"] == []
        assert call(c, a, "browser_scroll", session_id=sid, direction="up", pixels=200)["scrolled"]
        shot = rpc(c, a, "tools/call", {"name": "browser_screenshot", "arguments": {"session_id": sid}})["result"]
        assert not shot.get("isError")
        assert any(x["type"] == "image" and x["mimeType"] == "image/png" for x in shot["content"])
        assert used(env.ledger, "user-a") == 6
        assert call(c, a, "browser_session_close", session_id=sid)["closed"]
        assert used(env.ledger, "user-a") == 6


def test_quarantined_session_only_owner_can_retry_cleanup(env, keys, monkeypatch):
    a, b = issue(keys), issue(keys, "user-b")
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        pool = env.pools[0]
        original = pool.close_all
        async def failed_close():
            raise RuntimeError("synthetic close failure")
        monkeypatch.setattr(pool, "close_all", failed_close)
        assert not call(c, a, "browser_session_close", session_id=sid)["closed"]
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        assert "error" in call(c, b, "browser_session_close", session_id=sid)
        monkeypatch.setattr(pool, "close_all", original)
        assert call(c, a, "browser_session_close", session_id=sid)["closed"]
        assert pool.closed


def test_entrypoint_fails_closed_without_explicit_sandbox_and_rejects_owner_env(monkeypatch):
    import public_entrypoint as entry
    monkeypatch.delenv("NANOU_PUBLIC_SANDBOX_ONLY", raising=False)
    with pytest.raises(RuntimeError, match="Explicit"):
        entry.create_app()
    monkeypatch.setenv("NANOU_PUBLIC_SANDBOX_ONLY", "true")
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "synthetic-owner-test")
    with pytest.raises(RuntimeError, match="Owner configuration"):
        entry.create_app()


def test_postgres_mcp_usage_survives_application_reopen(keys, verifier):
    import os
    dsn = os.environ.get("NANOU_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("requires dedicated PostgreSQL sandbox test database")
    from postgres_sandbox import PostgresSandboxLedger
    subject = "synthetic-" + str(uuid4())
    a, b = issue(keys, subject), issue(keys, "synthetic-" + str(uuid4()))
    pools = []

    def fresh():
        ledger = PostgresSandboxLedger(dsn, pro_price_mga=25000)
        app, mcp, runtime = create_public_mcp_app(
            verifier, SandboxTenantGate(ledger), lambda: FakePool(pools),
            owner_settings=OWNER_CONFIG,
        )
        return SimpleNamespace(app=app, ledger=ledger, runtime=runtime)

    first = fresh()
    with client(first) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        assert "error" in call(c, b, "browser_snapshot", session_id=sid)
        assert "text" in call(c, a, "browser_snapshot", session_id=sid)
        assert used(first.ledger, subject) == 2
    assert pools[0].closed
    second = fresh()
    with client(second) as c:
        assert used(second.ledger, subject) == 2
        assert "error" in call(c, a, "browser_session_status", session_id=sid)
        new = call(c, a, "browser_session_create", url="https://example.com/new")["session_id"]
        assert new != sid
        assert used(second.ledger, subject) == 3
        assert call(c, a, "browser_session_close", session_id=new)["closed"]


def test_manual_lease_blocks_all_model_access_and_requires_separate_approval(env, keys):
    from functools import partial
    from tenant_policy import AccessDenied
    a, b = issue(keys), issue(keys, "user-b")
    ctx = TenantContext(account_id(CONFIG.issuer, "user-a"))
    other = TenantContext(account_id(CONFIG.issuer, "user-b"))
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        with pytest.raises(AccessDenied):
            c.portal.call(env.runtime.begin_manual, other, sid)

        async def model_attempt():
            reset = PRINCIPAL.set(ctx)
            try:
                with pytest.raises(AccessDenied):
                    await env.runtime.begin_manual(ctx, sid)
            finally:
                PRINCIPAL.reset(reset)

        c.portal.call(model_attempt)
        lease = c.portal.call(partial(env.runtime.begin_manual, ctx, sid, ttl_seconds=60))
        assert lease["expires_in_seconds"] == 60
        calls = list(env.pools[0].calls)
        before = used(env.ledger, "user-a")
        for name in ("browser_session_status", "browser_snapshot", "browser_form_controls",
                     "browser_navigate", "browser_scroll", "browser_screenshot", "browser_session_close"):
            args = {"session_id": sid}
            if name == "browser_navigate":
                args["url"] = "https://example.com/other"
            if name == "browser_scroll":
                args.update(direction="down", pixels=200)
            assert "error" in call(c, a, name, **args)
        assert env.pools[0].calls == calls
        assert used(env.ledger, "user-a") == before
        assert "error" in call(c, b, "browser_snapshot", session_id=sid)
        with pytest.raises(AccessDenied):
            c.portal.call(env.runtime.begin_manual, ctx, sid)
        with pytest.raises(AccessDenied):
            c.portal.call(env.runtime.end_manual, other, sid, lease["lease_id"])
        with pytest.raises(AccessDenied):
            c.portal.call(env.runtime.end_manual, ctx, sid, str(uuid4()))
        names = {x["name"] for x in rpc(c, a, "tools/list")["result"]["tools"]}
        assert names == PUBLIC_TOOLS
        assert c.post("/api/manual/approve", headers={"Authorization": "Bearer " + a}).status_code == 404
        assert c.portal.call(env.runtime.end_manual, ctx, sid, lease["lease_id"])["closed"]
        assert env.pools[0].closed
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        new = call(c, a, "browser_session_create", url="https://example.com/new")["session_id"]
        assert new != sid


def test_manual_expiry_closes_not_resumes(env, keys):
    from dataclasses import replace
    a = issue(keys)
    ctx = TenantContext(account_id(CONFIG.issuer, "user-a"))
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        c.portal.call(env.runtime.begin_manual, ctx, sid)
        async def expire():
            slot = env.runtime._slots[ctx.account]
            slot.manual = replace(slot.manual, expires_monotonic=time.monotonic() - 1)
        c.portal.call(expire)
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        assert env.pools[0].closed
        assert not any(x[0] == "snapshot" for x in env.pools[0].calls)


def test_manual_close_failure_stays_quarantined(env, keys, monkeypatch):
    a = issue(keys)
    ctx = TenantContext(account_id(CONFIG.issuer, "user-a"))
    with client(env) as c:
        sid = call(c, a, "browser_session_create", url="https://example.com/")["session_id"]
        lease = c.portal.call(env.runtime.begin_manual, ctx, sid)
        pool = env.pools[0]
        original = pool.close_all
        async def failed():
            raise RuntimeError("synthetic close failure")
        monkeypatch.setattr(pool, "close_all", failed)
        result = c.portal.call(env.runtime.end_manual, ctx, sid, lease["lease_id"])
        assert result["closed"] is False
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        monkeypatch.setattr(pool, "close_all", original)
        assert c.portal.call(env.runtime.end_manual, ctx, sid, lease["lease_id"])["closed"]
        assert pool.closed
