import asyncio
from types import SimpleNamespace

import pytest
from advanced_navigation import AdvancedNavigation, MAX_EXPLICIT_TABS


class Page:
    def __init__(self, url="https://example.com/"):
        self.url = url
        self.closed = False
        self.front = False
        self.fail = False
        self.actions = []

    def is_closed(self):
        return self.closed

    async def title(self):
        return "Example"

    async def bring_to_front(self):
        self.front = True

    async def goto(self, url, **kw):
        self.actions.append(("goto", url))
        if self.fail:
            raise RuntimeError("simulated failure")
        self.url = url

    async def close(self, **kw):
        self.closed = True

    def locator(self, name):
        assert name == "body"
        return self

    async def inner_text(self, **kw):
        return "Example example public text"

    async def set_viewport_size(self, size):
        self.actions.append(("viewport", size))


class Context:
    def __init__(self, page):
        self.all_pages = [page]
        self.fail_next = False

    @property
    def pages(self):
        return [p for p in self.all_pages if not p.closed]

    async def new_page(self):
        p = Page("about:blank")
        p.fail = self.fail_next
        self.all_pages.append(p)
        return p


class Pool:
    def __init__(self):
        self.sessions = {}
        for name in ("a", "b"):
            p = Page()
            self.sessions[name] = SimpleNamespace(
                page=p, context=Context(p), managed_tabs={}, lock=asyncio.Lock()
            )

    def get(self, session_id):
        if session_id not in self.sessions:
            raise ValueError("Unknown session")
        return self.sessions[session_id]


@pytest.fixture
def setup():
    pool = Pool()
    revoked = []

    async def validate(url):
        if not url.startswith("https://example.com/"):
            raise ValueError("Blocked destination")
        return url

    return pool, AdvancedNavigation(pool, validate, revoked.append), revoked


def run(coro):
    return asyncio.run(coro)


def test_tab_identity_is_stable_and_session_local(setup):
    pool, nav, revoked = setup
    first = run(nav.list_tabs("a"))["tabs"][0]["tab_id"]
    assert run(nav.list_tabs("a"))["tabs"][0]["tab_id"] == first
    new = run(nav.create_tab("a", "https://example.com/path?secret=fake#anchor"))
    assert new["url"] == "https://example.com/path"
    assert len(run(nav.list_tabs("a"))["tabs"]) == 2
    assert len(run(nav.list_tabs("b"))["tabs"]) == 1
    for fn in (nav.switch_tab, nav.close_tab):
        with pytest.raises(ValueError):
            run(fn("b", new["tab_id"]))
    run(nav.switch_tab("a", first))
    assert pool.sessions["a"].page is pool.sessions["a"].context.pages[0]
    assert revoked == ["a", "a"]


def test_closing_active_tab_chooses_remaining_and_disallows_last(setup):
    pool, nav, _ = setup
    first = run(nav.list_tabs("a"))["tabs"][0]["tab_id"]
    second = run(nav.create_tab("a", "https://example.com/"))["tab_id"]
    assert run(nav.close_tab("a", second))["active_tab_id"] == first
    with pytest.raises(ValueError, match="last"):
        run(nav.close_tab("a", first))
    assert len(pool.sessions["a"].context.pages) == 1


def test_tab_limit_counts_unmanaged_pages(setup):
    pool, nav, _ = setup
    context = pool.sessions["a"].context
    for _ in range(MAX_EXPLICIT_TABS - 1):
        context.all_pages.append(Page())
    assert len(run(nav.list_tabs("a"))["tabs"]) == 1
    with pytest.raises(ValueError, match="limit"):
        run(nav.create_tab("a", "https://example.com/"))


def test_private_destination_and_failure_do_not_leave_new_tab(setup):
    pool, nav, revoked = setup
    context = pool.sessions["a"].context
    with pytest.raises(ValueError):
        run(nav.create_tab("a", "http://127.0.0.1/"))
    context.fail_next = True
    with pytest.raises(RuntimeError, match="simulated"):
        run(nav.create_tab("a", "https://example.com/"))
    assert len(context.pages) == 1 and not revoked


def test_closed_pages_are_not_switchable(setup):
    pool, nav, _ = setup
    first = run(nav.list_tabs("a"))["tabs"][0]["tab_id"]
    new = run(nav.create_tab("a", "https://example.com/"))["tab_id"]
    pool.sessions["a"].page.closed = True
    with pytest.raises(ValueError):
        run(nav.switch_tab("a", new))
    run(nav.switch_tab("a", first))
    assert len(run(nav.list_tabs("a"))["tabs"]) == 1


def test_reload_is_fresh_guarded_navigation_and_revokes_approval(setup):
    pool, nav, revoked = setup
    page = pool.sessions["a"].page
    assert run(nav.reload_get("a"))["navigation"] == "fresh_get"
    assert page.actions == [("goto", "https://example.com/")]
    assert revoked == ["a"]
    page.url = "file:///etc/passwd"
    with pytest.raises(ValueError):
        run(nav.reload_get("a"))
    assert len(page.actions) == 1


def test_literal_find_and_viewport_bounds(setup):
    pool, nav, _ = setup
    assert run(nav.find_text("a", "EXAMPLE"))["matches"] == 2
    assert run(nav.find_text("a", ".*"))["matches"] == 0
    assert run(nav.resize("a", 800, 600))["width"] == 800
    for query in ("", "x" * 201, None):
        with pytest.raises(ValueError):
            run(nav.find_text("a", query))
    for w, h in ((True, 600), (319, 600), (1000, 1201)):
        with pytest.raises(ValueError):
            run(nav.resize("a", w, h))


def test_revoke_only_matching_session_approvals():
    from credential_approval import CredentialApprovalRegistry
    registry = CredentialApprovalRegistry()
    registry.approve("session-a", "DEMO")
    registry.approve("session-b", "DEMO")
    registry.revoke_session("session-a")
    assert not registry.consume("session-a", "DEMO")
    assert registry.consume("session-b", "DEMO")


def test_tab_metadata_never_returns_userinfo(setup):
    pool, nav, _ = setup
    pool.sessions["a"].page.url = "https://user:synthetic-password@example.com/path?token=fake#fragment"
    assert run(nav.list_tabs("a"))["tabs"][0]["url"] == "https://example.com/path"
