"""HTTP + MCP synthetic human workflow. No real login or browser credentials."""
import base64
import copy
import os
import re
from types import SimpleNamespace
from uuid import uuid4

import pytest
from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from commercial_store import SandboxLedger, account_id
from human_console import COOKIE, HumanSessions, compose_sandbox_apps, create_human_console
from profile_consent import ProfileConsentRegistry
from public_mcp import create_public_mcp_app
from public_profile_store import SandboxProfileStore
from public_runtime import PRINCIPAL
from tenant_policy import SandboxTenantGate, TenantContext
from test_public_mcp import CONFIG, OWNER_CONFIG, FakePool, keys, verifier, issue, call, rpc

MCP_ORIGIN = "https://public-browser.example.org"
HUMAN = "https://human-browser.example.org"
DEMO = "https://example.org"
FRAME = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR2sAAAAASUVORK5CYII=")
STATE = {"cookies": [], "origins": [{"origin": DEMO, "localStorage": [
    {"name": "demo", "value": "synthetic-test-preference-42"}]}]}


class DemoPool(FakePool):
    async def demo_frame(self, sid):
        self._session(sid)
        self.calls.append(("demo_frame", sid))
        return FRAME

    async def demo_input(self, sid, action, value):
        self._session(sid)
        self.calls.append(("demo_input", action, value))

    async def capture_demo(self, sid, origin):
        self._session(sid)
        assert origin == DEMO
        self.calls.append(("capture_demo", sid))
        return copy.deepcopy(STATE)

    async def restore_demo(self, origin, state):
        assert origin == DEMO and state == STATE
        self.restored = copy.deepcopy(state)
        return await self.create(origin + "/")


@pytest.fixture
def env(tmp_path, verifier):
    ledger = SandboxLedger(tmp_path / "human.sqlite", pro_price_mga=25000)
    pools = []
    mcp, _, runtime = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), lambda: DemoPool(pools),
        owner_settings=OWNER_CONFIG,
    )
    sessions = HumanSessions()
    store = SandboxProfileStore(ledger, keys={"test-v1": os.urandom(32)}, active_key="test-v1",
                                test_origins=frozenset({DEMO}), consent=ProfileConsentRegistry())
    human = create_human_console(runtime, store, sessions, console_origin=HUMAN, demo_origin=DEMO)
    app = compose_sandbox_apps(mcp, human, mcp_origin=MCP_ORIGIN, human_origin=HUMAN)
    return SimpleNamespace(app=app, runtime=runtime, ledger=ledger, pools=pools, sessions=sessions, store=store)


def context(subject):
    return TenantContext(account_id(CONFIG.issuer, subject))


def human_login(env, c, subject, **options):
    # Simulate the trusted human-auth callback; there is no public issuance route.
    response = PlainTextResponse("synthetic callback")
    env.sessions.attach_after_verified_login(response, context(subject), **options)
    header = response.headers["set-cookie"]
    assert "Secure" in header and "HttpOnly" in header and "SameSite=strict" in header
    assert "Path=/" in header and "Domain=" not in header
    cookie = response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
    c.cookies.set(COOKIE, cookie, domain="human-browser.example.org", path="/")


def form_token(response):
    assert response.status_code == 200, response.text[:150]
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


def field(response, name):
    return re.search(r'name="' + name + r'" value="([^"]+)"', response.text)[1]


def post(c, response, verb, **fields):
    return c.post(HUMAN + "/human/action", headers={"Origin": HUMAN},
                  data={"csrf": form_token(response), "action": verb, **fields})


def test_full_human_workflow_and_private_state(env, keys):
    a = issue(keys, "user-a")
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sid = call(c, a, "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-a")
        page = c.get(HUMAN + "/human")
        assert "Take manual control" in page.text
        assert page.headers["cache-control"].startswith("no-store")
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        manual = post(c, page, "takeover", session_id=sid, confirm="yes")
        lease = field(manual, "lease_id")
        assert "Manual control active" in manual.text
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        assert "error" in call(c, a, "browser_screenshot", session_id=sid)
        frame = post(c, manual, "frame", session_id=sid, lease_id=lease)
        assert frame.status_code == 200 and base64.b64encode(FRAME).decode() in frame.text
        typed = post(c, frame, "text", session_id=sid, lease_id=lease, value="only synthetic demo")
        assert typed.status_code == 200
        assert "only synthetic demo" not in typed.text
        assert ("demo_input", "text", "only synthetic demo") in env.pools[0].calls
        clicked = post(c, typed, "click", session_id=sid, lease_id=lease, x="40", y="20")
        assert clicked.status_code == 200
        saved = post(c, clicked, "save", session_id=sid, lease_id=lease, origin=DEMO, confirm="yes")
        assert "Encrypted test profile saved" in saved.text
        assert "synthetic-test-preference-42" not in saved.text
        pid = field(saved, "profile_id")
        duplicate = post(c, clicked, "save", session_id=sid, lease_id=lease, origin=DEMO, confirm="yes")
        assert duplicate.status_code == 403
        assert len(env.store.list_metadata(context("user-a"))) == 1
        closed = post(c, saved, "release", session_id=sid, lease_id=lease, confirm="yes")
        assert closed.status_code == 200 and env.pools[0].closed
        restored = post(c, closed, "restore", profile_id=pid, origin=DEMO, confirm="yes")
        assert restored.status_code == 200 and "Test profile restored" in restored.text
        assert "synthetic-test-preference-42" not in restored.text
        new_sid, new_lease = field(restored, "session_id"), field(restored, "lease_id")
        assert new_sid != sid and env.pools[1].restored == STATE
        assert "error" in call(c, a, "browser_snapshot", session_id=new_sid)
        closed = post(c, restored, "release", session_id=new_sid, lease_id=new_lease, confirm="yes")
        revoked = post(c, closed, "revoke", profile_id=pid, confirm="yes")
        assert revoked.status_code == 200 and "No saved profiles" in revoked.text
        assert env.store.list_metadata(context("user-a")) == []


def test_separate_origin_cookie_and_csrf(env, keys):
    a = issue(keys)
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sid = call(c, a, "browser_session_create", url=DEMO + "/")["session_id"]
        assert c.get(HUMAN + "/human").status_code == 401
        assert c.get(HUMAN + "/human", headers={"Authorization": "Bearer " + a}).status_code == 401
        human_login(env, c, "user-a")
        page = c.get(HUMAN + "/human")
        payload = {"csrf": form_token(page), "action": "takeover", "session_id": sid, "confirm": "yes"}
        assert c.get(MCP_ORIGIN + "/human").status_code == 404
        assert c.get("https://wrong.example.org/human").status_code == 404
        assert c.get("http://human-browser.example.org/human").status_code == 404
        assert c.post(HUMAN + "/human/action", data=payload).status_code == 403
        assert c.post(HUMAN + "/human/action", headers={"Origin": MCP_ORIGIN}, data=payload).status_code == 403
        assert c.post(HUMAN + "/human/action", headers={"Origin": HUMAN},
                      data={**payload, "csrf": "bad"}).status_code == 403
        assert c.post(HUMAN + "/human/action", headers={"Origin": HUMAN},
                      data={**payload, "confirm": ""}).status_code == 400
        assert call(c, a, "browser_session_status", session_id=sid)["session_id"] == sid
        assert c.post(HUMAN + "/human/action", headers={"Origin": HUMAN},
                      data=payload).status_code == 403
        assert c.get(HUMAN + "/human").status_code == 200
        env.sessions.revoke(context("user-a"))
        assert c.get(HUMAN + "/human").status_code == 401


def test_cross_tenant_and_no_mcp_issuance(env, keys):
    a, b = issue(keys), issue(keys, "user-b")
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sa = call(c, a, "browser_session_create", url=DEMO + "/")["session_id"]
        sb = call(c, b, "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-b")
        page = c.get(HUMAN + "/human")
        assert field(page, "session_id") == sb and sa not in page.text
        rejected = post(c, page, "takeover", session_id=sa, confirm="yes")
        assert rejected.status_code == 400
        assert call(c, a, "browser_session_status", session_id=sa)["session_id"] == sa
        reset = PRINCIPAL.set(context("user-b"))
        try:
            with pytest.raises(ValueError):
                env.sessions.attach_after_verified_login(PlainTextResponse(""), context("user-b"))
        finally:
            PRINCIPAL.reset(reset)
        assert len(rpc(c, a, "tools/list")["result"]["tools"]) == 8


def test_synthetic_browser_adapter_requires_explicit_single_origin():
    from public_browser_pool import PublicBrowserPool
    with pytest.raises(ValueError):
        PublicBrowserPool(frozenset({DEMO, "https://example.com"}), human_demo_origin=DEMO)
    pool = PublicBrowserPool(frozenset({DEMO}))
    assert pool.human_demo_origin is None
    enabled = PublicBrowserPool(frozenset({DEMO}), human_demo_origin=DEMO)
    assert enabled.human_demo_origin == DEMO


@pytest.fixture
def clock(monkeypatch):
    # Do not advance the event loop, cookies or real JWT validation.
    import time
    import human_console
    import public_runtime
    import manual_control
    clock = SimpleNamespace(now=1000, time=time.time, gmtime=time.gmtime, strftime=time.strftime)
    clock.monotonic = lambda: clock.now
    for module in (human_console, public_runtime, manual_control):
        monkeypatch.setattr(module, "time", clock)
    return clock


def test_deliberate_activity_keeps_control_without_a_second_login(env, keys, clock):
    token = issue(keys)
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sid = call(c, token, "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-a")
        page = post(c, c.get(HUMAN + "/human"), "takeover", session_id=sid, confirm="yes")
        ref = {"session_id": sid, "lease_id": field(page, "lease_id")}
        assert "Continue manual control" in page.text and "Manual control ends at" in page.text
        slot = env.runtime._slots[context("user-a").account]
        session, = env.sessions._sessions.values()
        assert slot.manual.expires_monotonic == 1180 and session.expires == 1600
        for verb, extra in [
            ("click", {"x": "1", "y": "2"}),
            ("text", {"value": "test activity"}),
            ("key", {"value": "Tab"}),
            ("continue", {}),
        ]:
            clock.now += 160
            page = post(c, page, verb, **ref, **extra)
            assert page.status_code == 200 and field(page, "lease_id") == ref["lease_id"]
            assert slot.manual.expires_monotonic == clock.now + 180
            assert session.expires == clock.now + 600
        assert clock.now > 1600
        assert "error" in call(c, token, "browser_session_status")
        assert "error" in call(c, token, "browser_snapshot", session_id=sid)
        assert len(env.pools) == 1 and not env.pools[0].closed
        while clock.now < 4540:
            clock.now = min(4540, clock.now + 150)
            page = post(c, page, "continue", **ref)
            assert page.status_code == 200
        assert session.expires == session.absolute_expiry == 4600
        assert slot.manual.expires_monotonic == 4600
        clock.now = 4600
        assert post(c, page, "continue", **ref).status_code == 401
        assert call(c, token, "browser_session_status") == {"status": "no_active_session"}
        assert env.pools[0].closed


def test_no_background_invalid_replayed_or_post_expiry_renewal(env, keys, clock):
    token = issue(keys)
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sid = call(c, token, "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-a")
        page = post(c, c.get(HUMAN + "/human"), "takeover", session_id=sid, confirm="yes")
        ref = {"session_id": sid, "lease_id": field(page, "lease_id")}
        session, = env.sessions._sessions.values()
        slot = env.runtime._slots[context("user-a").account]
        clock.now += 100
        frame = post(c, page, "frame", **ref)
        assert frame.status_code == 200
        assert post(c, page, "continue", **ref).status_code == 403
        assert post(c, frame, "continue", **ref, ttl_seconds="900").status_code == 400
        page = c.get(HUMAN + "/human")
        assert post(c, page, "continue", session_id=sid, lease_id=str(uuid4())).status_code == 400
        page = c.get(HUMAN + "/human")
        assert slot.manual.expires_monotonic == 1180 and session.expires == 1600
        clock.now = 1180
        assert post(c, page, "continue", **ref).status_code == 400
        assert env.pools[0].closed and session.expires == 1600
        clock.now = 1600
        assert c.get(HUMAN + "/human").status_code == 401
        with pytest.raises(ValueError):
            env.sessions.live_until(session, active=True)


def test_manual_extension_respects_explicit_lifetime_other_account_and_logout(env, keys, clock):
    with TestClient(env.app, base_url=MCP_ORIGIN) as c:
        sid = call(c, issue(keys), "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-a", ttl_seconds=90)
        page = post(c, c.get(HUMAN + "/human"), "takeover", session_id=sid, confirm="yes")
        ref = {"session_id": sid, "lease_id": field(page, "lease_id")}
        slot = env.runtime._slots[context("user-a").account]
        session, = env.sessions._sessions.values()
        clock.now += 40
        page = post(c, page, "continue", **ref)
        assert page.status_code == 200
        assert session.expires == slot.manual.expires_monotonic == 1090
        env.sessions.revoke(context("user-a"))
        assert post(c, page, "continue", **ref).status_code == 401
        with pytest.raises(ValueError):
            env.sessions.live_until(session, active=True)
        other = call(c, issue(keys, "user-b"), "browser_session_create", url=DEMO + "/")["session_id"]
        human_login(env, c, "user-b")
        page = c.get(HUMAN + "/human")
        assert field(page, "session_id") == other
        assert post(c, page, "continue", **ref).status_code == 400
        assert slot.manual.expires_monotonic == 1090


@pytest.mark.parametrize("duration", [None, False, 0, 59, 901, "600"])
def test_invalid_callback_lifetime_never_opts_into_renewal(duration):
    sessions = HumanSessions()
    with pytest.raises(ValueError):
        sessions.attach_after_verified_login(PlainTextResponse(""), context("user-a"), ttl_seconds=duration)
    assert not sessions._sessions
