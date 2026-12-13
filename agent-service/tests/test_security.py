import asyncio
import socket

import pytest
import server
from starlette.testclient import TestClient

from server import (
    LLM_TOOLS,
    app,
    _high_impact_target,
    validate_fetch_limit,
    validate_local_cdp_url,
    validate_fetch_urls,
    validate_public_url,
    validate_search_limit,
    validate_search_options,
    validate_search_query,
)


def test_accepts_public_http_urls():
    assert validate_public_url("https://example.com/path?q=1") == "https://example.com/path?q=1"
    assert validate_public_url("http://example.org/") == "http://example.org/"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://localhost:9223/json",
        "https://sub.localhost/",
        "http://127.0.0.1/",
        "http://192.168.1.10/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "https://user:password@example.com/",
        "https://example.com/" + ("x" * 2050),
    ],
)
def test_rejects_unsafe_urls(url):
    with pytest.raises(ValueError):
        validate_public_url(url)


def test_flags_consequential_click_targets():
    assert _high_impact_target("Pay now")
    assert _high_impact_target("Pay")
    assert _high_impact_target("Payment")
    assert _high_impact_target("Checkout")
    assert _high_impact_target("Transfer")
    assert _high_impact_target("Send")
    assert _high_impact_target("Submit")
    assert _high_impact_target("Delete")
    assert _high_impact_target("Delete account")
    assert _high_impact_target("Confirm")
    assert _high_impact_target("Confirm transfer")
    assert not _high_impact_target("Open account settings")
    assert not _high_impact_target("Read documentation")


def test_health_is_public_but_control_api_fails_closed(monkeypatch):
    monkeypatch.delenv("NANOU_AGENT_API_KEY", raising=False)
    client = TestClient(app)
    assert client.get("/healthz").status_code == 200
    assert client.get("/").status_code == 200
    # HEAD probes are used by some hosting/monitoring checks and must remain public too.
    assert client.head("/healthz").status_code == 200
    assert client.head("/").status_code == 200
    response = client.post(
        "/api/agent/runs",
        json={"goal": "find a contact email", "start_url": "https://example.com"},
    )
    assert response.status_code == 503
    assert "NANOU_AGENT_API_KEY" in response.json()["error"]


def test_control_api_requires_bearer_auth(monkeypatch):
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "test-only-token")
    client = TestClient(app)
    response = client.post(
        "/api/agent/runs",
        json={"goal": "find a contact email", "start_url": "https://example.com"},
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    response = client.post(
        "/api/agent/runs",
        headers={"Authorization": "Bearer test-only-token"},
        json={"goal": "find a contact email", "start_url": "https://example.com"},
    )
    # Authentication passes; autonomous execution is then rejected because no
    # LLM key is configured, proving that the API is not accidentally open.
    assert response.status_code == 503
    assert "NANOU_LLM_API_KEY" in response.json()["error"]

def test_mcp_control_endpoint_fails_closed_without_token(monkeypatch):
    monkeypatch.delenv("NANOU_AGENT_API_KEY", raising=False)
    client = TestClient(app)
    response = client.get("/mcp")
    assert response.status_code == 503
    assert "NANOU_AGENT_API_KEY" in response.json()["error"]


def test_authenticated_mcp_initialize_and_tools_list(monkeypatch):
    import asyncio

    import httpx
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from server import mcp_app

    monkeypatch.setenv("NANOU_AGENT_API_KEY", "test-only-token")

    async def exercise_mcp_client():
        # Start the same FastMCP lifespan used by the deployed Starlette app.
        async with mcp_app.router.lifespan_context(mcp_app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                headers={"Authorization": "Bearer test-only-token"},
                timeout=httpx.Timeout(15.0, read=30.0),
            ) as http_client:
                async with streamable_http_client(
                    "http://testserver/mcp",
                    http_client=http_client,
                    terminate_on_close=True,
                ) as (read_stream, write_stream, get_session_id):
                    async with ClientSession(read_stream, write_stream) as session:
                        initialized = await session.initialize()
                        assert initialized.protocolVersion
                        assert initialized.serverInfo.name
                        assert get_session_id(), "MCP initialize did not establish a stateful session"

                        listed = await session.list_tools()
                        tool_names = {tool.name for tool in listed.tools}
                        assert {
                            "browser_session_create",
                            "browser_navigate",
                            "browser_snapshot",
                            "browser_session_close",
                            "browser_credential_status",
                            "browser_fill_saved_login",
                            "browser_open_ui",
                            "browser_form_controls",
                            "browser_select",
                            "browser_check",
                            "browser_scroll",
                            "browser_tabs_list", "browser_tab_create", "browser_tab_switch",
                            "browser_tab_close", "browser_reload", "browser_find_text", "browser_resize_viewport",
                        } <= tool_names

                        # Verify UI discovery and content over the same authenticated
                        # MCP transport lifecycle; do not restart its session manager.
                        tool = next(x for x in listed.tools if x.name == "browser_open_ui")
                        meta = tool.model_dump(by_alias=True).get("_meta") or {}
                        assert meta.get("ui", {}).get("resourceUri") == server.MCP_APP_URI
                        assert meta.get("openai/outputTemplate") == server.MCP_APP_URI
                        resources = await session.list_resources()
                        assert any(str(r.uri) == server.MCP_APP_URI for r in resources.resources)
                        data = await session.read_resource(server.MCP_APP_URI)
                        assert len(data.contents) == 1
                        content = data.contents[0].model_dump(by_alias=True)
                        assert content.get("mimeType") == "text/html;profile=mcp-app"
                        html = content.get("text", "")
                        for marker in (
                            "ui/initialize",
                            "ui/notifications/initialized",
                            '"tools/call"',
                            "browser_session_create",
                            "browser_form_controls",
                            "browser_screenshot",
                            "window.parent.postMessage",
                        ):
                            assert marker in html

    asyncio.run(exercise_mcp_client())



def test_mcp_control_endpoint_rejects_wrong_bearer_token(monkeypatch):
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "test-only-token")
    client = TestClient(app)
    response = client.get(
        "/mcp",
        headers={"Authorization": "Bearer incorrect-token"},
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_click_blocks_high_impact_element_even_when_css_selector_hides_label(monkeypatch):
    import asyncio

    from server import pool

    class FakePage:
        async def wait_for_timeout(self, _milliseconds):
            return None

    class FakeLocator:
        async def evaluate(self, _script):
            return "Pay now"

        async def click(self, **_kwargs):
            pytest.fail("A consequential button must not be clicked.")

    class FakeSession:
        def __init__(self):
            self.lock = asyncio.Lock()
            self.page = FakePage()

    session = FakeSession()
    locator = FakeLocator()

    async def fake_locator(_page, _target, _action):
        return locator

    monkeypatch.setattr(pool, "get", lambda _session_id: session)
    monkeypatch.setattr(pool, "_locator", fake_locator)

    result = asyncio.run(pool.click("test-session", "css:button.primary"))

    assert result["blocked"] is True
    assert "consequential action" in result["reason"]


def test_press_blocks_enter_when_form_contains_high_impact_submit(monkeypatch):
    import asyncio

    from server import pool

    class FakePage:
        async def wait_for_timeout(self, _milliseconds):
            return None

    class FakeLocator:
        async def evaluate(self, _script):
            return "button Pay now"

        async def press(self, *_args, **_kwargs):
            pytest.fail("Enter must not submit a consequential form.")

    class FakeSession:
        def __init__(self):
            self.lock = asyncio.Lock()
            self.page = FakePage()

    session = FakeSession()
    locator = FakeLocator()

    async def fake_locator(_page, _target, _action):
        return locator

    monkeypatch.setattr(pool, "get", lambda _session_id: session)
    monkeypatch.setattr(pool, "_locator", fake_locator)

    result = asyncio.run(pool.press("test-session", "Email", "Enter"))

    assert result["blocked"] is True
    assert "consequential action" in result["reason"]



def test_search_query_is_trimmed_and_bounded():
    assert validate_search_query("  Madagascar news  ") == "Madagascar news"
    with pytest.raises(ValueError):
        validate_search_query("   ")
    with pytest.raises(ValueError):
        validate_search_query("x" * 501)


@pytest.mark.parametrize("value", [0, 11, True, "5"])
def test_search_result_limit_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        validate_search_limit(value)


def test_search_result_limit_accepts_supported_values():
    assert validate_search_limit(1) == 1
    assert validate_search_limit(10) == 10


@pytest.mark.parametrize("value", [499, 12001, True, "12000"])
def test_fetch_text_limit_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        validate_fetch_limit(value)


def test_fetch_text_limit_accepts_supported_values():
    assert validate_fetch_limit(500) == 500
    assert validate_fetch_limit(12000) == 12000


def test_autonomous_runner_has_search_and_fetch_tools():
    names = {
        tool["function"]["name"]
        for tool in LLM_TOOLS
    }
    assert {"search", "fetch", "navigate", "snapshot", "click", "fill"} <= names


@pytest.mark.parametrize(
    "urls",
    [
        [],
        ["https://example.com"] * 11,
        "https://example.com",
        ["file:///etc/passwd"],
        ["http://127.0.0.1"],
        ["https://user:pass@example.com"],
    ],
)
def test_fetch_many_rejects_invalid_url_lists(urls):
    with pytest.raises(ValueError):
        validate_fetch_urls(urls)


def test_fetch_many_accepts_one_to_ten_public_http_urls():
    urls = ["https://example.com", "https://example.org/path"]
    assert validate_fetch_urls(urls) == urls


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:9223",
        "http://192.168.1.8:9223",
        "http://0.0.0.0:9223",
        "http://user@localhost:9223",
        "http://localhost",
        "http://localhost:99999",
        "http://localhost:9223/json",
        "http://localhost:9223/?token=secret",
    ],
)
def test_cdp_url_rejects_nonlocal_or_ambiguous_endpoints(url):
    with pytest.raises(ValueError):
        validate_local_cdp_url(url)


def test_cdp_url_accepts_loopback_only():
    assert validate_local_cdp_url("http://127.0.0.1:9223") == "http://127.0.0.1:9223"
    assert validate_local_cdp_url("http://localhost:9223/") == "http://localhost:9223"
    assert validate_local_cdp_url("http://[::1]:9223") == "http://[::1]:9223"


def test_autonomous_runner_exposes_batch_fetch():
    names = {tool["function"]["name"] for tool in LLM_TOOLS}
    assert "fetch_many" in names


@pytest.mark.parametrize(
    ("recency", "category"),
    [
        ("minute", "web"),
        ("any", "social"),
        ("", "news"),
        ("year", ""),
    ],
)
def test_search_options_reject_unsupported_filters(recency, category):
    with pytest.raises(ValueError):
        validate_search_options(recency, category)


def test_search_options_normalize_recency_and_category():
    assert validate_search_options(" WEEK ", "News") == ("week", "news")
    assert validate_search_options("any", "research") == ("any", "research")


def test_browser_route_guard_blocks_private_and_unsafe_requests(monkeypatch):
    from server import BrowserPool

    class FakeRequest:
        def __init__(self, url):
            self.url = url

    class FakeRoute:
        def __init__(self, url):
            self.request = FakeRequest(url)
            self.action = None

        async def abort(self, reason):
            self.action = ("abort", reason)

        async def continue_(self):
            self.action = ("continue", None)

    async def host_is_public(host):
        return host == "example.com"

    async def exercise():
        pool = BrowserPool()
        results = {}
        for url in (
            "http://169.254.169.254/latest/meta-data/",
            "http://127.0.0.1:9222/json",
            "file:///etc/passwd",
            "ftp://example.com/file",
        ):
            route = FakeRoute(url)
            await pool._guard_route(route)
            results[url] = route.action

        for url in (
            "https://example.com/public",
            "data:text/plain,hello",
            "blob:https://example.com/session-id",
            "about:blank",
        ):
            route = FakeRoute(url)
            await pool._guard_route(route)
            results[url] = route.action
        return results

    monkeypatch.setattr(server, "_host_is_public", host_is_public)
    results = asyncio.run(exercise())

    assert all(
        results[url] == ("abort", "blockedbyclient")
        for url in (
            "http://169.254.169.254/latest/meta-data/",
            "http://127.0.0.1:9222/json",
            "file:///etc/passwd",
            "ftp://example.com/file",
        )
    )
    assert all(
        results[url] == ("continue", None)
        for url in (
            "https://example.com/public",
            "data:text/plain,hello",
            "blob:https://example.com/session-id",
            "about:blank",
        )
    )


def test_public_dns_decision_is_not_cached(monkeypatch):
    answers = []

    def fake_getaddrinfo(host, _port, _family, _socktype):
        answers.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0))]

    monkeypatch.setattr(server.socket, "getaddrinfo", fake_getaddrinfo)
    server.HOST_CACHE.pop("nanou-test-public.invalid", None)
    assert asyncio.run(server._host_is_public("nanou-test-public.invalid")) is True
    assert asyncio.run(server._host_is_public("nanou-test-public.invalid")) is True
    assert answers == ["nanou-test-public.invalid", "nanou-test-public.invalid"]
    assert "nanou-test-public.invalid" not in server.HOST_CACHE


def test_close_all_disconnects_without_closing_attached_cdp_browser():
    from server import BrowserPool

    class FakeBrowser:
        closed = False

        def is_connected(self):
            return True

        async def close(self):
            self.closed = True

    class FakePlaywright:
        stopped = False

        async def stop(self):
            self.stopped = True

    pool = BrowserPool()
    browser = FakeBrowser()
    playwright = FakePlaywright()
    pool._browser = browser
    pool._playwright = playwright
    pool._using_cdp = True
    asyncio.run(pool.close_all())
    assert browser.closed is False
    assert playwright.stopped is True
    assert pool._using_cdp is False


def test_fetch_uses_ephemeral_context_without_evicting_live_sessions(monkeypatch):
    import server

    class FakePage:
        url = "https://example.com/"
        async def goto(self, *_args, **_kwargs):
            return None
        async def wait_for_timeout(self, _ms):
            return None

    class FakeContext:
        def __init__(self):
            self.closed = False
            self.page = FakePage()
        async def route(self, *_args, **_kwargs):
            return None
        async def new_page(self):
            return self.page
        async def close(self):
            self.closed = True

    class FakeBrowser:
        def __init__(self, context):
            self.context = context
        async def new_context(self, **_kwargs):
            return self.context

    context = FakeContext()
    async def fake_assert(url):
        return url
    async def fake_snapshot(_page):
        return {
            "url": "https://example.com/",
            "title": "Example Domain",
            "text": "x" * 1000,
            "elements": [
                {"tag": "a", "text": "Example", "href": "https://example.com/"},
            ],
            "truncated": False,
        }
    async def fake_browser():
        return FakeBrowser(context)

    monkeypatch.setattr(server, "_assert_public_url", fake_assert)
    monkeypatch.setattr(server.pool, "_ensure_browser", fake_browser)
    monkeypatch.setattr(server.pool, "_snapshot_page", fake_snapshot)
    monkeypatch.setattr(
        server.pool,
        "create",
        lambda _url: pytest.fail("Fetch must not evict/use a persistent browser session."),
    )

    result = asyncio.run(server.fetch_public_page("https://example.com/", 500))

    assert result["title"] == "Example Domain"
    assert len(result["content"]) == 500
    assert result["truncated"] is True
    assert result["links"][0]["url"] == "https://example.com/"
    assert context.closed is True


def test_press_blocks_high_impact_link_without_form(monkeypatch):
    from server import pool

    class FakePage:
        async def wait_for_timeout(self, _milliseconds):
            return None

    class FakeLocator:
        async def evaluate(self, script):
            # Simulate the actual DOM script: the old implementation returned
            # an empty label when the activated link was not inside a form.
            return "Pay now" if "const label = [" in script else ""

        async def press(self, *_args, **_kwargs):
            pytest.fail("Enter must not activate a high-impact link.")

    class FakeSession:
        def __init__(self):
            self.lock = asyncio.Lock()
            self.page = FakePage()

    session = FakeSession()
    locator = FakeLocator()
    async def fake_locator(_page, _target, _action):
        return locator

    monkeypatch.setattr(pool, "get", lambda _session_id: session)
    monkeypatch.setattr(pool, "_locator", fake_locator)

    result = asyncio.run(pool.press("test-session", "css:a.buy", "Enter"))

    assert result["blocked"] is True
    assert "consequential action" in result["reason"]


def test_search_uses_temporary_context_without_evicting_live_sessions(monkeypatch):
    import server

    class FakeLocator:
        async def evaluate_all(self, _script):
            return [
                {
                    "title": "Example result",
                    "url": "https://example.org/article",
                    "snippet": "A source snippet.",
                },
            ]

    class FakePage:
        async def goto(self, *_args, **_kwargs):
            return None
        async def wait_for_timeout(self, _milliseconds):
            return None
        def locator(self, _selector):
            return FakeLocator()

    class FakeContext:
        closed = False
        def __init__(self):
            self.page = FakePage()
        async def route(self, *_args, **_kwargs):
            return None
        async def new_page(self):
            return self.page
        async def close(self):
            self.closed = True

    class FakeBrowser:
        def __init__(self, context):
            self.context = context
        async def new_context(self, **_kwargs):
            return self.context

    context = FakeContext()
    browser = FakeBrowser(context)

    async def fake_assert(url):
        return url

    async def fake_browser():
        return browser

    monkeypatch.setattr(server, "_assert_public_url", fake_assert)
    monkeypatch.setattr(server.pool, "_ensure_browser", fake_browser)
    monkeypatch.setattr(
        server.pool,
        "create",
        lambda _url: pytest.fail("Search must not allocate/evict a persistent browser session."),
    )

    result = asyncio.run(server.search_public_web("test query", 3))

    assert result["result_count"] == 1
    assert result["results"][0]["url"] == "https://example.org/article"
    assert context.closed is True


def test_expire_sessions_evicts_oldest_without_looping_over_capacity(monkeypatch):
    import server
    from server import BrowserPool, BrowserSession

    class FakeContext:
        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    class FakePage:
        pass

    monkeypatch.setattr(server, "MAX_SESSIONS", 2)
    now = server.time.time()
    pool = BrowserPool()
    contexts = {}
    for session_id, age in (
        ("expired", server.SESSION_TTL_SECONDS + 60),
        ("active-old", 60),
        ("active-new", 5),
    ):
        context = FakeContext()
        contexts[session_id] = context
        pool._sessions[session_id] = BrowserSession(
            session_id=session_id,
            context=context,
            page=FakePage(),
            last_used_at=now - age,
        )

    asyncio.run(pool._expire_sessions())

    assert list(pool._sessions) == ["active-new"]
    assert contexts["expired"].closed is True
    assert contexts["active-old"].closed is True
    assert contexts["active-new"].closed is False



def test_create_closes_partial_context_when_page_creation_fails(monkeypatch):
    import server
    from server import BrowserPool

    class FakeContext:
        def __init__(self):
            self.closed = False

        async def route(self, *_args, **_kwargs):
            return None

        async def new_page(self):
            raise RuntimeError("synthetic page creation failure")

        async def close(self):
            self.closed = True

    context = FakeContext()

    class FakeBrowser:
        async def new_context(self, **_kwargs):
            return context

    async def fake_assert_public_url(url):
        return url

    async def fake_browser():
        return FakeBrowser()

    monkeypatch.setattr(server, "_assert_public_url", fake_assert_public_url)
    pool = BrowserPool()
    monkeypatch.setattr(pool, "_ensure_browser", fake_browser)

    with pytest.raises(RuntimeError, match="synthetic page creation failure"):
        asyncio.run(pool.create("https://example.com"))

    assert context.closed is True
    assert pool._sessions == {}


def test_create_returns_bounded_error_when_context_creation_stalls(monkeypatch):
    import server
    from server import BrowserPool

    class FakeBrowser:
        async def new_context(self, **_kwargs):
            await asyncio.sleep(0.2)

    async def fake_assert_public_url(url):
        return url

    async def fake_browser():
        return FakeBrowser()

    monkeypatch.setattr(server, "_assert_public_url", fake_assert_public_url)
    monkeypatch.setattr(server, "BROWSER_CONTEXT_CREATE_TIMEOUT_SECONDS", 0.01)
    pool = BrowserPool()
    monkeypatch.setattr(pool, "_ensure_browser", fake_browser)

    with pytest.raises(RuntimeError, match="Browser session startup timed out"):
        asyncio.run(pool.create("https://example.com"))

    assert pool._sessions == {}


def test_concurrent_creates_respect_session_cap(monkeypatch):
    import server
    from server import BrowserPool

    class FakePage:
        url = "about:blank"

        async def goto(self, url, **_kwargs):
            self.url = url
            await asyncio.sleep(0.01)

        async def wait_for_timeout(self, _milliseconds):
            await asyncio.sleep(0)

    class FakeContext:
        def __init__(self):
            self.closed = False
            self.page = FakePage()

        async def route(self, *_args, **_kwargs):
            return None

        async def new_page(self):
            return self.page

        async def close(self):
            self.closed = True

    class FakeBrowser:
        async def new_context(self, **_kwargs):
            return FakeContext()

    async def fake_assert_public_url(url):
        return url

    async def fake_browser():
        return FakeBrowser()

    monkeypatch.setattr(server, "MAX_SESSIONS", 2)
    monkeypatch.setattr(server, "_assert_public_url", fake_assert_public_url)
    pool = BrowserPool()
    monkeypatch.setattr(pool, "_ensure_browser", fake_browser)

    async def create_many():
        return await asyncio.gather(
            *(pool.create(f"https://example.com/{index}") for index in range(5))
        )

    asyncio.run(create_many())

    assert len(pool._sessions) == 2
    assert len({session.session_id for session in pool._sessions.values()}) == 2


def test_max_sessions_setting_is_bounded(monkeypatch):
    from server import _max_sessions

    monkeypatch.setenv("NANOU_MAX_SESSIONS", "2")
    assert _max_sessions() == 2

    monkeypatch.setenv("NANOU_MAX_SESSIONS", "99")
    assert _max_sessions() == 8

    monkeypatch.setenv("NANOU_MAX_SESSIONS", "not-an-int")
    assert _max_sessions() == 8


def test_max_queued_runs_setting_is_bounded(monkeypatch):
    from server import _max_queued_runs

    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "0")
    assert _max_queued_runs() == 0

    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "25")
    assert _max_queued_runs() == 25

    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "999")
    assert _max_queued_runs() == 100

    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "not-an-int")
    assert _max_queued_runs() == 10


def test_run_registry_bounds_queue_and_concurrent_execution(monkeypatch):
    from server import RunRegistry, RunQueueFullError

    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")
    monkeypatch.setenv("NANOU_MAX_CONCURRENT_RUNS", "1")
    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "1")

    async def allow_public_url(url):
        return url

    monkeypatch.setattr(server, "_assert_public_url", allow_public_url)
    registry = RunRegistry()
    release = asyncio.Event()
    active = 0
    peak_active = 0

    async def fake_run_autonomous(*_args):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        try:
            await release.wait()
            return {"status": "completed", "session_id": None, "answer": "synthetic test result"}
        finally:
            active -= 1

    monkeypatch.setattr(server, "_run_autonomous", fake_run_autonomous)

    async def exercise():
        first = await registry.start("first synthetic task", "https://example.com", None, 1)
        await asyncio.sleep(0)
        second = await registry.start("second synthetic task", "https://example.com", None, 1)
        await asyncio.sleep(0)

        assert first.status == "running"
        assert second.status == "queued"
        with pytest.raises(RunQueueFullError, match="queue is full"):
            await registry.start("overflow synthetic task", "https://example.com", None, 1)

        release.set()
        await asyncio.gather(first.task, second.task)
        assert first.status == "completed"
        assert second.status == "completed"
        assert peak_active == 1
        assert active == 0

    asyncio.run(exercise())


def test_run_registry_prunes_old_terminal_records(monkeypatch):
    from server import RunRecord, RunRegistry

    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")
    registry = RunRegistry()
    for index in range(105):
        record = RunRecord(
            run_id=f"finished-{index}",
            goal="synthetic",
            start_url=None,
            session_id=None,
            max_steps=1,
            status="completed",
            created_at=float(index),
            finished_at=float(index),
        )
        registry.records[record.run_id] = record

    registry._prune_records()

    assert len(registry.records) == 100
    assert "finished-0" not in registry.records
    assert "finished-4" not in registry.records
    assert "finished-5" in registry.records
    assert "finished-104" in registry.records


def test_run_queue_overflow_returns_http_429(monkeypatch):
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "test-only-token")

    async def queue_full(*_args, **_kwargs):
        raise server.RunQueueFullError("Autonomous run queue is full.")

    monkeypatch.setattr(server.runs, "start", queue_full)
    client = TestClient(app)
    response = client.post(
        "/api/agent/runs",
        headers={"Authorization": "Bearer test-only-token"},
        json={"goal": "synthetic task", "start_url": "https://example.com"},
    )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "5"
    assert response.json()["error"] == "Autonomous run queue is full."


def test_run_registry_bounds_pending_url_validation_admissions(monkeypatch):
    from server import RunRegistry, RunQueueFullError

    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")
    monkeypatch.setenv("NANOU_MAX_CONCURRENT_RUNS", "1")
    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "1")

    registry = RunRegistry()
    validation_gate = asyncio.Event()
    both_validating = asyncio.Event()
    execution_gate = asyncio.Event()
    validation_count = 0
    active = 0
    peak_active = 0

    async def delayed_public_url(url):
        nonlocal validation_count
        validation_count += 1
        if validation_count == 2:
            both_validating.set()
        await validation_gate.wait()
        return url

    async def fake_run_autonomous(*_args):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        try:
            await execution_gate.wait()
            return {"status": "completed", "session_id": None, "answer": "synthetic admission result"}
        finally:
            active -= 1

    monkeypatch.setattr(server, "_assert_public_url", delayed_public_url)
    monkeypatch.setattr(server, "_run_autonomous", fake_run_autonomous)

    async def exercise():
        first_admission = asyncio.create_task(
            registry.start("first admission", "https://example.com", None, 1)
        )
        second_admission = asyncio.create_task(
            registry.start("second admission", "https://example.com", None, 1)
        )
        await asyncio.wait_for(both_validating.wait(), timeout=2)

        assert registry._pending_admissions == 2
        with pytest.raises(RunQueueFullError, match="queue is full"):
            await registry.start("overflow admission", "https://example.com", None, 1)

        validation_gate.set()
        first, second = await asyncio.gather(first_admission, second_admission)
        await asyncio.sleep(0)
        assert first.status == "running"
        assert second.status == "queued"
        assert registry._pending_admissions == 0

        execution_gate.set()
        await asyncio.gather(first.task, second.task)
        assert peak_active == 1
        assert active == 0

    asyncio.run(exercise())


def test_run_registry_releases_admission_slot_when_validation_is_cancelled(monkeypatch):
    from server import RunRegistry

    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")
    monkeypatch.setenv("NANOU_MAX_CONCURRENT_RUNS", "1")
    monkeypatch.setenv("NANOU_MAX_QUEUED_RUNS", "0")

    registry = RunRegistry()
    validation_started = asyncio.Event()

    async def wait_for_validation(_url):
        validation_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(server, "_assert_public_url", wait_for_validation)

    async def exercise():
        admission = asyncio.create_task(
            registry.start("cancelled validation", "https://example.com", None, 1)
        )
        await asyncio.wait_for(validation_started.wait(), timeout=2)
        assert registry._pending_admissions == 1

        admission.cancel()
        with pytest.raises(asyncio.CancelledError):
            await admission

        assert registry._pending_admissions == 0
        assert registry.records == {}

    asyncio.run(exercise())
