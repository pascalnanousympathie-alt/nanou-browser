"""Real MCP/Chromium with synthetic signed OAuth access tokens.

Resource server and renewed access token only; not external IdP login,
refresh grant or real ChatGPT consent. No real user credentials.
"""
import json
import time
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient
import server
from oauth_resource import OAuthSettings, OAuthVerifier
from test_private_mcp_chromium import FixturePool, ORIGIN, parse


def test_oauth_token_renewal_preserves_live_context(monkeypatch):
    cfg = OAuthSettings(
        "https://identity.example.org/", "https://identity.example.org/jwks",
        "https://browser.example.org/mcp", "synthetic-owner", "synthetic-client",
        "nanou:mcp", request_offline_access=True,
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    public.update(kid="synthetic-oauth-key", alg="RS256", use="sig")
    verifier = OAuthVerifier(cfg)

    async def jwks():
        return {"keys": [public]}

    monkeypatch.setattr(verifier, "_fetch_jwks", jwks)
    monkeypatch.setattr(server, "configured_oauth", lambda: verifier)
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "synthetic-only-owner-key")
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", "false")
    monkeypatch.delenv("NANOU_BROWSER_CDP_URL", raising=False)
    monkeypatch.delenv("NANOU_DATABASE_URL", raising=False)
    monkeypatch.setattr(server, "MAX_SESSIONS", 1)
    monkeypatch.setattr(server, "LOW_MEMORY_MODE", True)
    pool = FixturePool()
    monkeypatch.setattr(server, "pool", pool)
    now = int(time.time())

    def issue(**changes):
        claims = dict(iss=cfg.issuer, aud=cfg.resource, sub=cfg.owner_sub,
                      azp=cfg.client_id, scope=cfg.scope, iat=now, exp=now+300,
                      jti="initial")
        claims.update(changes)
        return jwt.encode(claims, key, algorithm="RS256",
                          headers={"kid": "synthetic-oauth-key"})

    headers = {"Authorization": "Bearer "+issue(),
               "Accept": "application/json, text/event-stream"}
    seq = 0
    with TestClient(server.app, base_url="https://browser.example.org") as c:
        def rpc(method, params=None):
            nonlocal seq
            seq += 1
            response = c.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": seq, "method": method, "params": params or {},
            })
            message = parse(response)
            assert message.get("id") == seq and "error" not in message
            return response, message["result"]

        def handshake():
            response, data = rpc("initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "synthetic-oauth-ci", "version": "1"},
            })
            transport = response.headers.get("mcp-session-id")
            assert transport
            headers["Mcp-Session-Id"] = transport
            headers["MCP-Protocol-Version"] = data["protocolVersion"]
            assert c.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "method": "notifications/initialized",
            }).status_code == 202
            return transport

        def call(name, **args):
            _, value = rpc("tools/call", {"name": name, "arguments": args})
            assert not value.get("isError")
            data = value.get("structuredContent")
            if data is None:
                data = json.loads(value["content"][0]["text"])
            assert "error" not in data
            return data

        try:
            challenge = c.post("/mcp", json={})
            assert challenge.status_code == 401
            assert cfg.metadata_url in challenge.headers["WWW-Authenticate"]
            assert "offline_access" in challenge.headers["WWW-Authenticate"]
            metadata = c.get("/.well-known/oauth-protected-resource/mcp")
            assert metadata.status_code == 200 and metadata.json() == cfg.metadata()
            assert cfg.owner_sub not in metadata.text and cfg.client_id not in metadata.text
            first = handshake()
            _, tools = rpc("tools/list")
            assert len(tools["tools"]) == 54
            assert {"file_text_stats", "file_diff", "file_csv_profile", "file_json_profile"} <= {t["name"] for t in tools["tools"]}
            for changed in (
                {"aud": "https://another.example.org/mcp"},
                {"sub": "different-owner"},
                {"azp": "different-client"},
                {"scope": "offline_access"},
                {"iat": now-600, "exp": now-60},
            ):
                denied = {**headers, "Authorization": "Bearer "+issue(**changed)}
                assert c.post("/mcp", headers=denied, json={}).status_code == 401
            opened = call("browser_session_create", url=ORIGIN+"/")
            sid = opened["session_id"]
            call("browser_click", session_id=sid, target="css:#demo-button")
            assert "Clicked successfully" in call("browser_snapshot", session_id=sid)["text"]
            headers.pop("Mcp-Session-Id")
            headers["Authorization"] = "Bearer "+issue(jti="renewed", exp=now+600)
            second = handshake()
            assert first != second
            assert call("browser_session_status")["session_id"] == sid
            assert "Clicked successfully" in call("browser_snapshot", session_id=sid)["text"]
            assert c.post("/api/profile/save", headers=headers, json={}).status_code == 401
            assert c.post("/api/credentials/authorize", headers=headers, json={}).status_code == 401
            assert call("browser_session_close", session_id=sid)["closed"]
        finally:
            c.portal.call(pool.close_all)
    assert not pool._sessions and pool._browser is None
