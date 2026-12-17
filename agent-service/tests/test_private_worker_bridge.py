import json
from hashlib import sha256

import private_worker_bridge as bridge
import private_worker_gateway as gateway

SYNTHETIC = "print(42)"
TOKEN = "z" * 43
IMAGE = "sha256:" + "a" * 64
RESULT = {"status": "completed", "output": "42\n", "exit_code": 0, "cleanup_verified": True}


def enable(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENDPOINT", "https://worker.example.org/v1/execute")
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_AUTH_TOKEN", TOKEN)
    monkeypatch.delenv("NANOU_AGENT_API_KEY", raising=False)
    monkeypatch.delenv("NANOU_PRIVATE_MCP_TOKEN", raising=False)


def test_disabled(monkeypatch):
    monkeypatch.delenv("NANOU_PRIVATE_WORKER_ENABLED", raising=False)
    assert bridge.worker_status() == {"status": "disabled", "execution_available": False}
    assert "error" in bridge.worker_execute(SYNTHETIC)


def test_invalid(monkeypatch):
    enable(monkeypatch)
    for url in ("", "http://example.org/v1/execute", "https://example.org/v1/execute?x=1",
                "https://example.org:abc/v1/execute", "https://user:pass@example.org/v1/execute"):
        monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENDPOINT", url)
        assert bridge.worker_status()["status"] == "configuration_invalid"


def test_missing_or_reused_token(monkeypatch):
    enable(monkeypatch)
    monkeypatch.delenv("NANOU_PRIVATE_WORKER_AUTH_TOKEN")
    assert bridge.worker_status()["status"] == "configuration_invalid"
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("NANOU_AGENT_API_KEY", TOKEN)
    assert bridge.worker_status()["status"] == "configuration_invalid"


def test_bridge_to_gateway_admission(monkeypatch):
    enable(monkeypatch)
    settings = gateway.Settings(TOKEN, IMAGE, frozenset({sha256(SYNTHETIC.encode()).hexdigest()}))
    calls = []
    def runner(image, data, timeout):
        calls.append((image, data, timeout))
        return RESULT
    def post(endpoint, token, payload):
        assert endpoint == "https://worker.example.org/v1/execute"
        return gateway.dispatch(settings, "Bearer " + token, json.dumps(payload).encode(), runner)
    monkeypatch.setattr(bridge, "_post", post)
    assert bridge.worker_status() == {"status": "configured_unverified", "execution_available": False}
    assert bridge.worker_execute(SYNTHETIC, 5) == RESULT
    assert "error" in bridge.worker_execute("print(43)", 5)
    assert "error" in bridge.worker_execute(SYNTHETIC, True)
    assert "error" in bridge.worker_execute("x"*16385)
    assert calls == [(IMAGE, SYNTHETIC.encode(), 5)]


def test_gateway_auth_and_input(monkeypatch):
    settings = gateway.Settings(TOKEN, IMAGE, frozenset({sha256(SYNTHETIC.encode()).hexdigest()}))
    def denied(*_):
        raise AssertionError("Unexpected execution")
    assert gateway.dispatch(settings, "Bearer wrong", b"{}", denied)[0] == 401
    assert gateway.dispatch(settings, "Bearer "+TOKEN, b'{"source":"x","source":"y","timeout_seconds":1}', denied)[0] == 400
    assert gateway.dispatch(settings, "Bearer "+TOKEN, b'{"source":"x","timeout_seconds":true}', denied)[0] == 400
    monkeypatch.delenv("NANOU_PRIVATE_WORKER_GATEWAY_ENABLED", raising=False)
    import pytest
    with pytest.raises(ValueError):
        gateway.Settings.from_environment()


def test_bad_reply_and_transport_redaction(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(bridge, "_post", lambda *_: (200, {**RESULT, "cleanup_verified": False}))
    assert "error" in bridge.worker_execute(SYNTHETIC)
    def failing(*_):
        raise RuntimeError(TOKEN)
    monkeypatch.setattr(bridge, "_post", failing)
    result = bridge.worker_execute(SYNTHETIC)
    assert "error" in result and TOKEN not in str(result)


def test_http_client_fixed_tls_and_no_redirect(monkeypatch):
    import httpx
    calls = []
    original = httpx.Client
    def handler(request):
        calls.append(request.url.host)
        assert request.headers["authorization"] == "Bearer "+TOKEN
        return httpx.Response(302, headers={"Location": "https://other.example.org/"})
    def factory(**kw):
        assert kw["verify"] is True and kw["trust_env"] is False and kw["follow_redirects"] is False
        return original(transport=httpx.MockTransport(handler), **kw)
    monkeypatch.setattr(httpx, "Client", factory)
    enable(monkeypatch)
    assert "error" in bridge.worker_execute(SYNTHETIC)
    assert calls == ["worker.example.org"]


def test_loopback_http_gateway():
    from threading import Thread
    from http.client import HTTPConnection
    settings = gateway.Settings(TOKEN, IMAGE, frozenset({sha256(SYNTHETIC.encode()).hexdigest()}))
    with gateway.Gateway(settings, port=0, runner=lambda *args: RESULT) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            def request(path, auth):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request("POST", path, json.dumps({"source": SYNTHETIC, "timeout_seconds": 5}),
                                 {"Content-Type": "application/json", "Authorization": auth})
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()
            assert request("/v1/execute", "Bearer wrong")[0] == 401
            assert request("/other", "Bearer "+TOKEN)[0] == 404
            assert request("/v1/execute", "Bearer "+TOKEN) == (200, RESULT)
        finally:
            server.shutdown()
            worker.join(timeout=3)

def test_explicit_status_probe_is_read_only_and_never_claims_execution(monkeypatch):
    enable(monkeypatch)
    calls = []
    def probe(endpoint, token):
        calls.append((endpoint, token))
        return 200, {"status": "gateway_authenticated", "protocol": "nanou-reviewed-worker-v1"}
    monkeypatch.setattr(bridge, "_probe", probe)
    assert bridge.worker_status() == {"status": "configured_unverified", "execution_available": False}
    assert not calls
    assert bridge.worker_status(True) == {"status": "gateway_authenticated", "execution_available": False}
    assert calls == [("https://worker.example.org/v1/execute", TOKEN)]
    monkeypatch.delenv("NANOU_PRIVATE_WORKER_ENABLED")
    assert bridge.worker_status(True)["status"] == "disabled"
    assert len(calls) == 1


def test_status_probe_denial_failure_busy_and_invalid_reply(monkeypatch):
    enable(monkeypatch)
    for code, reply, status in [
        (401, None, "gateway_denied"), (403, None, "gateway_denied"),
        (302, None, "gateway_unavailable"), (503, None, "gateway_unavailable"),
        (200, {"status": "gateway_authenticated", "protocol": "wrong"}, "gateway_response_invalid"),
        (200, {"status": "gateway_authenticated", "protocol": "nanou-reviewed-worker-v1", "extra": TOKEN},
         "gateway_response_invalid"),
    ]:
        monkeypatch.setattr(bridge, "_probe", lambda *_: (code, reply))
        assert bridge.worker_status(True) == {"status": status, "execution_available": False}
    def failure(*_):
        raise RuntimeError(TOKEN)
    monkeypatch.setattr(bridge, "_probe", failure)
    assert bridge.worker_status(True) == {"status": "gateway_unverified", "execution_available": False}
    assert bridge._SLOT.acquire(blocking=False)
    try:
        assert bridge.worker_status(True)["status"] == "gateway_busy"
    finally:
        bridge._SLOT.release()


def test_probe_client_tls_and_no_redirect_or_body(monkeypatch):
    import httpx
    enable(monkeypatch)
    calls = []
    original = httpx.Client
    responses = [
        httpx.Response(302, headers={"Location": "https://other.example.org/v1/status"}),
        httpx.Response(200, json={"status": "gateway_authenticated", "protocol": "nanou-reviewed-worker-v1"}),
        httpx.Response(200, content=b"x" * 4097, headers={"Content-Type": "application/json"}),
    ]
    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == "https://worker.example.org/v1/status"
        assert request.headers["authorization"] == "Bearer " + TOKEN
        assert request.content == b""
        calls.append(request.method)
        return responses.pop(0)
    def factory(**kw):
        assert kw["verify"] is True and kw["trust_env"] is False and kw["follow_redirects"] is False
        return original(transport=httpx.MockTransport(handler), **kw)
    monkeypatch.setattr(httpx, "Client", factory)
    assert bridge.worker_status(True)["status"] == "gateway_unavailable"
    assert bridge.worker_status(True)["status"] == "gateway_authenticated"
    assert bridge.worker_status(True)["status"] == "gateway_unverified"
    assert calls == ["GET", "GET", "GET"]


def test_real_gateway_status_requires_auth_and_does_not_run_code():
    from threading import Thread
    from http.client import HTTPConnection
    calls = []
    settings = gateway.Settings(TOKEN, IMAGE, frozenset({sha256(SYNTHETIC.encode()).hexdigest()}))
    def runner(*args):
        calls.append(args)
        return RESULT
    with gateway.Gateway(settings, port=0, runner=runner) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def request(path, auth, body=None, duplicate=False):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    if duplicate:
                        conn.putrequest("GET", path)
                        conn.putheader("Authorization", auth)
                        conn.putheader("Authorization", auth)
                        conn.endheaders()
                    else:
                        conn.request("GET", path, body=body, headers={"Authorization": auth})
                    response = conn.getresponse()
                    assert response.getheader("Cache-Control") == "no-store"
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()
            assert request("/v1/status", "Bearer wrong")[0] == 401
            assert request("/v1/status", "Bearer " + TOKEN, duplicate=True)[0] == 401
            assert request("/v1/status?x=1", "Bearer " + TOKEN)[0] == 404
            assert request("/v1/status", "Bearer " + TOKEN, body=b"x")[0] == 400
            assert request("/v1/status", "Bearer " + TOKEN) == (
                200, {"status": "gateway_authenticated", "protocol": "nanou-reviewed-worker-v1"})
            assert calls == []
        finally:
            server.shutdown()
            thread.join(timeout=3)
