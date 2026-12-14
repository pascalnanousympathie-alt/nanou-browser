"""Private opaque MCP credential tests; synthetic only, no provider requests."""
import base64
import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

import server


KEY = "a" * 43
OTHER_KEY = "b" * 43
OWNER = "local-test-owner-admin-token"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "configured_oauth", lambda: None)
    monkeypatch.setenv("NANOU_AGENT_API_KEY", OWNER)
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN", KEY)

    async def inner(scope, receive, send):
        await JSONResponse({"authorized": True})(scope, receive, send)

    return TestClient(server.BearerGuard(inner))


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_private_key_is_mcp_only_and_no_expiry(client):
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 200
    assert client.get("/mcp", headers=bearer(KEY)).status_code == 200
    for path in ("/api/credentials/authorize", "/api/agent/runs", "/api/workspace"):
        assert client.post(path, headers=bearer(KEY)).status_code == 401
    assert client.post("/api/credentials/authorize", headers=bearer(OWNER)).status_code == 200


def test_private_key_rotation_revokes_previous_value(client, monkeypatch):
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 200
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN", OTHER_KEY)
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 401
    assert client.post("/mcp", headers=bearer(OTHER_KEY)).status_code == 200
    monkeypatch.delenv("NANOU_PRIVATE_MCP_TOKEN")
    assert client.post("/mcp", headers=bearer(OTHER_KEY)).status_code == 401


@pytest.mark.parametrize("flag", ["false", "", "1"])
def test_private_key_requires_explicit_opt_in(client, monkeypatch, flag):
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", flag)
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 401


@pytest.mark.parametrize("value", ["short", "a" * 129, "a " * 25, ""])
def test_invalid_private_key_refused(client, monkeypatch, value):
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN", value)
    assert client.post("/mcp", headers=bearer(value)).status_code == 401


def test_existing_owner_key_still_required_for_configured_service(client, monkeypatch):
    monkeypatch.delenv("NANOU_AGENT_API_KEY")
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 503


def test_duplicate_authorization_headers_rejected(client):
    headers = [("authorization", "Bearer wrong"), ("authorization", "Bearer " + KEY)]
    assert client.post("/mcp", headers=headers).status_code == 401
    headers = [("authorization", "Bearer wrong"), ("authorization", "Bearer " + OWNER)]
    assert client.post("/api/credentials/authorize", headers=headers).status_code == 401


def test_non_ascii_header_rejected(client):
    assert client.post("/mcp", headers=[(b"authorization", b"Bearer \xff")]).status_code == 401


def test_render_generated_base64_format_is_accepted_mcp_only(client, monkeypatch):
    # Synthetic canonical 256-bit format, never a hosted secret.
    key = base64.b64encode(bytes([251, 255]) * 16).decode("ascii")
    assert "+" in key and "/" in key and key.endswith("=")
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN", key)
    assert server._private_token_valid(key)
    assert client.post("/mcp", headers=bearer(key)).status_code == 200
    assert client.post("/api/profile/save", headers=bearer(key)).status_code == 401
    assert client.post("/api/credentials/authorize", headers=bearer(key)).status_code == 401
    assert client.post("/mcp", headers=bearer(KEY)).status_code == 401
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", "false")
    assert client.post("/mcp", headers=bearer(key)).status_code == 401


@pytest.mark.parametrize("key", ["+" * 43 + "==", "/" * 42 + "=", "A" * 42 + "B=", "A" * 43 + "\\n="])
def test_malformed_padded_base64_not_accepted(key):
    assert not server._private_token_valid(key)
