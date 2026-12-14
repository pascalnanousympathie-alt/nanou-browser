import asyncio
import time
from types import SimpleNamespace
import server


def test_configurable_idle_ttl_bounds():
    assert server._session_idle_ttl_seconds({}) == 1800
    assert server._session_idle_ttl_seconds({"NANOU_BROWSER_IDLE_TTL_SECONDS":"28800"}) == 28800
    for invalid in ("bad", "-1", "1.0", "9"*100):
        assert server._session_idle_ttl_seconds({"NANOU_BROWSER_IDLE_TTL_SECONDS":invalid}) == 1800
    assert server._session_idle_ttl_seconds({"NANOU_BROWSER_IDLE_TTL_SECONDS":"1"}) == 1800
    assert server._session_idle_ttl_seconds({"NANOU_BROWSER_IDLE_TTL_SECONDS":"999999"}) == 28800


def test_resume_single_preserves_context_and_rejects_ambiguity(monkeypatch):
    async def check():
        pool = server.BrowserPool()
        monkeypatch.setattr(server, "pool", pool)
        pool._browser = SimpleNamespace(is_connected=lambda: True)
        page = SimpleNamespace(is_closed=lambda: False)
        now = time.time()
        session = server.BrowserSession("session-a", None, page, last_used_at=now-10)
        pool._sessions["session-a"] = session
        r = await server.browser_open_ui()
        assert r["status"] == "connected" and r["session_id"] == "session-a"
        assert "url" not in r and "title" not in r
        assert pool._sessions["session-a"] is session and session.last_used_at >= now
        assert (await server.browser_session_status())["session_id"] == "session-a"
        pool._sessions["session-b"] = server.BrowserSession("session-b", None, page)
        assert (await server.browser_session_status())["status"] == "multiple_sessions"
        pool._browser = SimpleNamespace(is_connected=lambda: False)
        assert (await server.browser_session_status())["status"] == "no_active_session"
        pool._sessions.clear()
        assert (await server.browser_session_status())["status"] == "no_active_session"
    asyncio.run(check())


def test_resume_expires_old_context(monkeypatch):
    async def check():
        pool = server.BrowserPool()
        closed = []
        async def close():
            closed.append(True)
        pool._browser = SimpleNamespace(is_connected=lambda: True)
        pool._sessions["old"] = server.BrowserSession("old", SimpleNamespace(close=close),
            SimpleNamespace(is_closed=lambda: False), last_used_at=time.time()-server.SESSION_TTL_SECONDS-1)
        assert (await pool.resume_single())["status"] == "no_active_session"
        assert closed == [True] and not pool._sessions
    asyncio.run(check())


def test_explicit_expired_id_is_not_revived(monkeypatch):
    async def check():
        pool = server.BrowserPool()
        monkeypatch.setattr(server, "pool", pool)
        expired = time.time()-server.SESSION_TTL_SECONDS-10
        session = server.BrowserSession("old", None, SimpleNamespace(is_closed=lambda: False),
                                        last_used_at=expired)
        pool._sessions["old"] = session
        result = await server.browser_session_status("old")
        assert result["status"] == "no_active_session"
        assert session.last_used_at == expired
        assert (await server.browser_session_status("unknown"))["status"] == "no_active_session"
    asyncio.run(check())
