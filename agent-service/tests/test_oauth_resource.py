"""Security regression tests: no real identity provider, credentials, or network."""
import asyncio
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

import oauth_resource as oauth
import server


@pytest.fixture
def config():
    return oauth.OAuthSettings(
        issuer="https://identity.example.org",
        jwks_url="https://identity.example.org/jwks",
        resource="https://browser.example.org/mcp",
        owner_sub="owner-123",
        client_id="registered-chatgpt-client",
        scope="nanou:mcp",
    )


@pytest.fixture
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update({"kid": "test-key", "use": "sig", "alg": "RS256"})
    return private, public


def issue(config, keys, **changes):
    now = int(time.time())
    claims = {
        "iss": config.issuer,
        "aud": config.resource,
        "sub": config.owner_sub,
        "client_id": config.client_id,
        "scope": config.scope,
        "iat": now,
        "exp": now + 300,
    }
    claims.update(changes)
    return jwt.encode(claims, keys[0], algorithm="RS256", headers={"kid": "test-key"})


def fake_verifier(config, keys):
    verifier = oauth.OAuthVerifier(config)

    async def jwks():
        return {"keys": [keys[1]]}

    verifier._fetch_jwks = jwks
    return verifier


def test_valid_access_token_and_cached_keys(config, keys):
    verifier = fake_verifier(config, keys)
    calls = 0

    async def jwks():
        nonlocal calls
        calls += 1
        return {"keys": [keys[1]]}

    verifier._fetch_jwks = jwks

    async def check():
        assert await verifier.verify(issue(config, keys))
        assert await verifier.verify(issue(config, keys, aud=[config.resource]))
        assert calls == 1

    asyncio.run(check())


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "https://attacker.example.org"},
        {"aud": "https://other.example.org/mcp"},
        {"aud": ["https://browser.example.org/mcp", "other-resource"]},
        {"sub": "someone-else"},
        {"scope": "openid email"},
        {"scope": "nanou:mcp:unrelated"},
        {"client_id": "other-client"},
        {"azp": "other-client"},
        {"iat": 100, "exp": 101},
        {"iat": 100, "exp": 100000000000},
    ],
)
def test_invalid_claims_fail_closed(config, keys, changes):
    assert not asyncio.run(fake_verifier(config, keys).verify(issue(config, keys, **changes)))


def test_wrong_signature_and_symmetric_algorithms_rejected(config, keys):
    verifier = fake_verifier(config, keys)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad = issue(config, (other, keys[1]))
    hs = jwt.encode({"sub": config.owner_sub}, "x" * 40, algorithm="HS256", headers={"kid": "test-key"})

    async def check():
        assert not await verifier.verify(bad)
        assert not await verifier.verify(hs)
        assert not await verifier.verify("not-a-token")

    asyncio.run(check())


def test_missing_or_invalid_config_does_not_advertise_oauth(monkeypatch):
    for key in oauth.CONFIG_KEYS:
        monkeypatch.delenv(key, raising=False)
    assert oauth.configured_oauth() is None
    monkeypatch.setenv("NANOU_OAUTH_ISSUER", "https://identity.example.org")
    assert oauth.configured_oauth() is None
    with pytest.raises(ValueError):
        oauth.OAuthSettings("https://127.0.0.1", "https://127.0.0.1/jwks",
                            "https://browser.example.org/mcp", "owner", "client", "nanou:mcp")
    with pytest.raises(ValueError):
        oauth.OAuthSettings("https://identity.example.org", "https://elsewhere.example.org/jwks",
                            "https://browser.example.org/mcp", "owner", "client", "nanou:mcp")


def test_resource_metadata_and_owner_approval_boundary(monkeypatch, config, keys):
    verifier = fake_verifier(config, keys)
    monkeypatch.setattr(server, "configured_oauth", lambda: verifier)
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "local-test-only-token")

    async def inner(scope, receive, send):
        await JSONResponse({"authorized": True})(scope, receive, send)

    client = TestClient(server.BearerGuard(inner))
    meta = client.get("/.well-known/oauth-protected-resource/mcp")
    assert meta.status_code == 200
    assert meta.json() == config.metadata()
    assert config.owner_sub not in meta.text
    assert "Cache-Control" in meta.headers
    challenge = client.get("/mcp")
    assert challenge.status_code == 401
    assert config.metadata_url in challenge.headers["WWW-Authenticate"]
    assert config.scope in challenge.headers["WWW-Authenticate"]
    token = issue(config, keys)
    headers = {"Authorization": "Bearer " + token}
    assert client.post("/mcp", headers=headers).status_code == 200
    assert client.post("/api/credentials/authorize", headers=headers).status_code == 401
    assert client.post("/api/agent/runs", headers=headers).status_code == 401
    assert client.post("/api/credentials/authorize", headers={"Authorization": "Bearer local-test-only-token"}).status_code == 200


def test_jwks_failure_does_not_authorize(monkeypatch, config, keys):
    verifier = fake_verifier(config, keys)

    async def broken():
        raise ValueError("bad jwks")

    monkeypatch.setattr(verifier, "_fetch_jwks", broken)
    assert not asyncio.run(verifier.verify(issue(config, keys)))
