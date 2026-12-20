"""Non-production Ed25519 test issuer and ASGI pilot. No hosted credentials."""
import asyncio
import json
import time
from dataclasses import replace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.testclient import TestClient

import neon_qa as qa
from commercial_store import account_id
from test_public_mcp import rpc, FakePool, call


ISSUER = "https://ep-fake.neonauth.c-1.us-west-2.aws.neon.tech/nanou_qa_auth/auth"
ORIGIN = "https://nanou-browser-oauth-qa.onrender.com"
ALICE = account_id(ISSUER, "alice")
PILOT = qa.Pilot(ISSUER, ORIGIN, qa.CHATGPT, frozenset({ALICE}))


@pytest.fixture
def provider(monkeypatch):
    key = Ed25519PrivateKey.generate()
    public = json.loads(jwt.algorithms.OKPAlgorithm.to_jwk(key.public_key()))
    public.update(kid="test", use="sig", alg="EdDSA")

    async def fetch(self):
        return {"keys": [public]}

    monkeypatch.setattr(qa.NeonPilotVerifier, "_fetch_jwks", fetch)

    def sign(**changes):
        now = int(time.time())
        claims = {"iss": ISSUER, "sub": "alice", "client_id": qa.CHATGPT, "iat": now,
                  "exp": now + 3600, "scope": "openid offline_access",
                  "aud": [ORIGIN + "/mcp", ISSUER + "/oauth2/userinfo"]}
        claims.update(changes)
        return jwt.encode(claims, key, algorithm="EdDSA", headers={"kid": "test"})
    return sign


def test_neon_pilot_separate_policy(provider):
    verify = qa.NeonPilotVerifier(PILOT)
    for aud in (ORIGIN + "/mcp", [ORIGIN + "/mcp"], [ISSUER + "/oauth2/userinfo", ORIGIN + "/mcp"]):
        assert asyncio.run(verify.authenticate(provider(aud=aud))).account == ALICE
    # ChatGPT adds OIDC email. It is never an account identifier.
    oidc = {"scope": "openid email offline_access", "email": "fixture@example.org"}
    assert asyncio.run(verify.authenticate(provider(**oidc))).account == ALICE
    assert asyncio.run(verify.authenticate(provider(sub="charlie", **oidc))) is None
    assert not asyncio.run(verify.verify(provider()))
    for bad in [
        {"iss": ISSUER + "/"}, {"sub": "unknown"}, {"aud": "https://owner.example.org/mcp"},
        {"aud": [ORIGIN + "/mcp", "https://other.example.org"]}, {"scope": "offline_access"},
        {"scope": "openid profile"}, {"azp": "other"}, {"client_id": qa.CHATGPT + ".invalid"},
        {"exp": 1}, {"exp": int(time.time()) + 7200}, {"client_id": None},
    ]:
        assert asyncio.run(verify.authenticate(provider(**bad))) is None
    assert asyncio.run(verify.authenticate("invalid")) is None
    for bad in ({"origin": "https://owner.onrender.com"}, {"issuer": "https://other.example.org/"},
                {"client": "https://chatgpt.com.other.example/oauth/client.json"},
                {"accounts": frozenset({"bad"})}):
        with pytest.raises(ValueError):
            replace(PILOT, **bad)


def test_invite_only_qa_mcp(monkeypatch, provider):
    monkeypatch.setattr(qa.os, "geteuid", lambda: 1001)
    for k in list(qa.os.environ):
        if k.startswith("NANOU_") or k == "DATABASE_URL":
            monkeypatch.delenv(k)
    for k, v in {"NANOU_NEON_QA_ONLY": "true", "NANOU_QA_ISSUER": ISSUER,
                 "RENDER_EXTERNAL_URL": ORIGIN, "NANOU_QA_ACCOUNTS": ALICE}.items():
        monkeypatch.setenv(k, v)
    for key in ("NANOU_AGENT_API_KEY", "NANOU_PUBLIC_DATABASE_URL", "DATABASE_URL", "NANOU_PAPI_TEST"):
        monkeypatch.setenv(key, "blocked")
        with pytest.raises(RuntimeError):
            qa.create_app()
        monkeypatch.delenv(key)
    with pytest.raises(ValueError):
        asyncio.run(qa.DemoPage()._approved_url("https://example.org/other"))
    pools = []
    monkeypatch.setattr(qa, "DemoPage", lambda: FakePool(pools))
    monkeypatch.delenv("NANOU_QA_ACCOUNTS")
    with TestClient(qa.create_app(), base_url=ORIGIN) as locked:
        assert locked.get("/healthz").status_code == 200
        assert locked.get("/.well-known/oauth-protected-resource/mcp").json() == PILOT.oauth().metadata()
        assert locked.get("/auth/login").status_code == 403
        rpc(locked, provider(), "tools/list", status=401)
        assert not pools
    monkeypatch.setenv("NANOU_QA_ACCOUNTS", ALICE)
    app = qa.create_app()
    with TestClient(app, base_url=ORIGIN) as c:
        for url in ("/", "/auth/login", "/auth/consent", "/auth/config"):
            response = c.get(url)
            assert response.status_code == 200
            assert ALICE not in response.text
            assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert c.get("/.well-known/oauth-protected-resource/mcp").json() == PILOT.oauth().metadata()
        assert c.get("/mcp").status_code == 405
        assert c.get("/api/agent/runs").status_code == 404
        for invalid in (None, "invalid", provider(sub="bob"), provider(aud=ORIGIN)):
            rpc(c, invalid, "tools/list", status=401)
        credential = provider()
        assert len(rpc(c, credential, "tools/list")["result"]["tools"]) == 8
        first = call(c, credential, "browser_session_create", url=qa.SITE)
        assert call(c, provider(), "browser_session_status")["session_id"] == first["session_id"]
        assert len(pools) == 1
    assert pools[0].closed
    monkeypatch.setenv("NANOU_QA_ACCOUNTS", ALICE + "," + account_id(ISSUER, "bob"))
    with TestClient(qa.create_app(), base_url=ORIGIN) as c:
        alice, bob = provider(), provider(sub="bob")
        sid = call(c, alice, "browser_session_create", url=qa.SITE)["session_id"]
        assert "error" in call(c, bob, "browser_session_status", session_id=sid)
        assert call(c, bob, "browser_session_status") == {"status": "no_active_session"}
        other = call(c, bob, "browser_session_create", url=qa.SITE)["session_id"]
        assert other != sid
        assert "error" in call(c, alice, "browser_snapshot", session_id=other)
        rpc(c, provider(sub="charlie"), "tools/list", status=401)
