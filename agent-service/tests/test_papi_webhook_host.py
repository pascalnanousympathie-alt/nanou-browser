import asyncio
import httpx
import pytest

import papi_webhook_host as host
import papi_webhook_entrypoint as entry


@pytest.fixture
def nonroot(monkeypatch):
    monkeypatch.setattr(host.os, "geteuid", lambda: 10001)


def request(app, method, path):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://sandbox.invalid") as client:
            return await client.request(method, path)
    return asyncio.run(run())


def test_disabled_host_has_no_receiver(nonroot, monkeypatch):
    monkeypatch.setenv("NANOU_PAPI_WEBHOOK_HOST_MODE", "disabled")
    def forbidden():
        raise AssertionError("Disabled host must not initialize the receiver.")
    monkeypatch.setattr(entry, "create_app", forbidden)
    app = host.create_app()
    assert request(app, "GET", "/healthz").json() == {"mode": "disabled", "sandbox": True}
    assert request(app, "POST", "/sandbox/papi/notify").status_code == 503
    assert request(app, "GET", "/mcp").status_code == 503


def test_active_host_requires_receiver_config(nonroot, monkeypatch):
    monkeypatch.setenv("NANOU_PAPI_WEBHOOK_HOST_MODE", "active")
    monkeypatch.delenv("NANOU_PAPI_WEBHOOK_SANDBOX_ONLY", raising=False)
    with pytest.raises(RuntimeError):
        host.create_app()


def test_active_health_and_dispatch(nonroot, monkeypatch):
    monkeypatch.setenv("NANOU_PAPI_WEBHOOK_HOST_MODE", "active")
    calls = []
    async def stub(scope, receive, send):
        calls.append(scope["path"])
        await send({"type":"http.response.start","status":400,"headers":[]})
        await send({"type":"http.response.body","body":b""})
    monkeypatch.setattr(entry, "create_app", lambda: stub)
    app = host.create_app()
    assert request(app, "GET", "/healthz").json() == {"mode":"active","sandbox":True}
    assert request(app, "POST", "/sandbox/papi/notify").status_code == 400
    assert calls == ["/sandbox/papi/notify"]


@pytest.mark.parametrize("mode", ["", "live", "production"])
def test_invalid_mode(nonroot, monkeypatch, mode):
    monkeypatch.setenv("NANOU_PAPI_WEBHOOK_HOST_MODE", mode)
    with pytest.raises(RuntimeError):
        host.create_app()
