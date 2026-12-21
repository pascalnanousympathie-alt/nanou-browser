import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from starlette.testclient import TestClient

import free_candidate as rc


def test_probe_never_exposes_mcp_or_runs_on_request(monkeypatch):
    visited = []

    async def navigate(url):
        visited.append(url)
        return True

    monkeypatch.setattr(rc, "check", navigate)
    with TestClient(rc.probe_app()) as client:
        assert client.post("/mcp").status_code == 404
        assert client.get("/healthz").json()["mcp"] is False
        assert client.get("/healthz").json()["mode"] == "probe"
    assert sorted(visited) == sorted(rc.PAGES)


@pytest.mark.parametrize("url", ["https://example.org/?x", "https://example.org.evil.test/",
                                 "http://127.0.0.1/", "https://example.org/private"])
def test_exact_destinations(url):
    with pytest.raises(ValueError):
        asyncio.run(rc.ReadOnlyPool()._approved_url(url))


def test_redirect_is_never_followed(monkeypatch):
    pool = rc.ReadOnlyPool()
    monkeypatch.setattr(pool, "_approved_url", AsyncMock())
    route = Mock()
    route.request = Mock(method="GET", url="https://example.org/", resource_type="document", redirected_from=None)
    route.fetch = AsyncMock(return_value=Mock(status=302))
    route.abort = AsyncMock()
    asyncio.run(pool._guard_route(route))
    route.fetch.assert_awaited_once_with(max_redirects=0, timeout=10000)
    route.abort.assert_awaited_once()


def test_no_ddl_or_owner_fallback(monkeypatch):
    from unittest.mock import MagicMock
    fake = MagicMock()
    monkeypatch.setattr(rc.FreeLedger, "_connection", fake)
    dsn = "host=test.neon.tech dbname=nanou_browser_sandbox_free_rc user=nanou_free_rc sslmode=verify-full"
    for invalid in (dsn.replace("verify-full", "require"), dsn.replace("free_rc", "owner"), dsn + " hostaddr=127.0.0.1"):
        with pytest.raises(ValueError):
            rc.ledger_for(invalid)
    fake.assert_not_called()
    gate = rc.FreeGate(rc.ledger_for(dsn))
    assert gate.ledger is not None
    calls = fake.return_value.__enter__.return_value.execute.call_args_list
    assert len(calls) == 4 and all(c.args[0].startswith("SELECT ") for c in calls)


@pytest.mark.parametrize("body,expected", [
    ("This domain is for use in documentation examples without needing permission.", True),
    ("Example Domain", "unexpected-page"),
    ("", "empty-page"),
])
def test_title_alone_cannot_prove_navigation(monkeypatch, body, expected):
    url = "https://example.org/"
    pool = Mock(expected_body=True)
    pool.create = AsyncMock()
    pool.snapshot = AsyncMock(return_value={"url": url, "title": "Example Domain", "text": body})
    pool.close_all = AsyncMock()
    monkeypatch.setattr(rc, "ReadOnlyPool", lambda: pool)
    assert asyncio.run(rc.check(url)) == expected
    pool.close_all.assert_awaited_once()


def test_profile_bound_to_account_and_authenticated():
    import os
    from cryptography.exceptions import InvalidTag
    vault = rc.profiles.Checkpoints(None, os.urandom(32), rc.PAGES)
    state = {"url": "https://example.org/", "storage": {"cookies": [], "origins": []}}
    blob = vault.encode("a", state)
    assert vault.decode("a", blob) == state
    with pytest.raises(InvalidTag):
        vault.decode("b", blob)
    with pytest.raises(InvalidTag):
        vault.decode("a", blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(ValueError):
        vault.encode("a", dict(state, url="http://127.0.0.1/"))
    assert "error" in asyncio.run(rc.profiles.perform(None, vault, "restore"))


def test_restricted_mcp_closed_until_checked():
    from free_rc_check import guarded
    app = guarded(None, {"test": "starting"})
    client = TestClient(app)
    assert client.post("/mcp").status_code == 503
    assert client.get("/healthz").json()["test"] == "starting"
