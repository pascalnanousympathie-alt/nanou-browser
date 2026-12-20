"""Hosted CI only: real browser with a deterministic synthetic page.

The actual origin/DNS guard runs before test-only response interception.
No third-party form submission, credentials or sandbox bypass.
"""
import asyncio
import os

import pytest

from public_browser_pool import PublicBrowserPool

ORIGIN = "https://example.org"
HTML = """<!doctype html><html><head><title>Nanou synthetic CI</title></head>
<body><h1>Synthetic browser validation</h1>
<label for="demo">Demo field</label>
<input id="demo" name="demo" oninput="localStorage.setItem('demo',this.value)">
<button type="button">Demo button</button></body></html>"""


class _FixtureContinuation:
    def __init__(self, route):
        self.route = route
        self.request = route.request

    async def continue_(self):
        await self.route.fulfill(status=200, content_type="text/html", body=HTML)

    async def abort(self, reason):
        await self.route.abort(reason)


class FixturePool(PublicBrowserPool):
    async def _guard_route(self, route):
        await super()._guard_route(_FixtureContinuation(route))


def test_actual_chromium_manual_capture_restore_and_isolation():
    assert os.geteuid() != 0
    assert not os.environ.get("NANOU_BROWSER_CDP_URL")

    async def exercise():
        pools = [FixturePool(frozenset({ORIGIN}), human_demo_origin=ORIGIN)
                 for _ in range(3)]
        try:
            session = await pools[0].create(ORIGIN + "/")
            sid = session.session_id
            assert (await pools[0].status(sid))["title"] == "Nanou synthetic CI"
            assert "Synthetic browser validation" in (await pools[0].snapshot(sid))["text"]
            assert (await pools[0].demo_frame(sid)).startswith(b"\x89PNG\r\n\x1a\n")
            with pytest.raises(ValueError):
                await pools[0].navigate(sid, "https://example.com/")
            await session.page.locator("#demo").focus()
            await pools[0].demo_input(sid, "text", "synthetic-ci-value")
            assert await session.page.locator("#demo").input_value() == "synthetic-ci-value"
            state = await pools[0].capture_demo(sid, ORIGIN)
            assert any(o["origin"] == ORIGIN and {"name": "demo", "value": "synthetic-ci-value"} in o["localStorage"] for o in state["origins"])
            isolated = await pools[1].create(ORIGIN + "/")
            assert await isolated.page.evaluate("localStorage.getItem('demo')") is None
            restored = await pools[2].restore_demo(ORIGIN, state)
            assert await restored.page.evaluate("localStorage.getItem('demo')") == "synthetic-ci-value"
            assert len({sid, isolated.session_id, restored.session_id}) == 3
        finally:
            for pool in pools:
                await pool.close_all()

    asyncio.run(exercise())


# Reuse only test identities and the existing human-consent HTTP helpers.
from base64 import b64decode
import re
from types import SimpleNamespace

from starlette.testclient import TestClient
from commercial_store import SandboxLedger
from human_console import HumanSessions, compose_sandbox_apps, create_human_console
from profile_consent import ProfileConsentRegistry
from public_mcp import create_public_mcp_app
from public_profile_store import SandboxProfileStore
from public_workspace import SandboxWorkspace
from tenant_policy import SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, keys, verifier, issue, call, used
from test_human_console import MCP_ORIGIN, HUMAN, context, human_login, field, post


def test_actual_mcp_human_profile_roundtrip(tmp_path, verifier, keys):
    """Real Chromium through ASGI/MCP and separately authenticated HTTP forms."""
    ledger = SandboxLedger(tmp_path / "hosted-human.sqlite", pro_price_mga=25000)
    pools = []

    def factory():
        pool = FixturePool(frozenset({ORIGIN}), human_demo_origin=ORIGIN)
        pools.append(pool)
        return pool

    workspace = SandboxWorkspace(ledger)
    mcp, _, runtime = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), factory,
        owner_settings=OWNER_CONFIG, workspace=workspace, connectors=True)
    sessions = HumanSessions()
    store = SandboxProfileStore(ledger, keys={"ci-v1": os.urandom(32)}, active_key="ci-v1",
                                test_origins=frozenset({ORIGIN}), consent=ProfileConsentRegistry())
    human = create_human_console(runtime, store, sessions, console_origin=HUMAN,
                                 demo_origin=ORIGIN, workspace=workspace)
    app = compose_sandbox_apps(mcp, human, mcp_origin=MCP_ORIGIN, human_origin=HUMAN)
    env = SimpleNamespace(sessions=sessions)
    a, b = issue(keys, "user-a"), issue(keys, "user-b")
    value = "synthetic-hosted-roundtrip"

    with TestClient(app, base_url=MCP_ORIGIN) as c:
        sid = call(c, a, "browser_session_create", url=ORIGIN + "/")["session_id"]
        a = issue(keys, "user-a", gty="refresh_token", jti="renewed")
        assert call(c, a, "browser_session_status") == {"status": "connected", "session_id": sid}
        assert call(c, a, "connector_invoke", connector="browser", tool="browser_session_status",
                    arguments={}) == {"status": "connected", "session_id": sid}
        assert call(c, b, "browser_session_status") == {"status": "no_active_session"}
        assert "Synthetic browser validation" in call(c, a, "browser_snapshot", session_id=sid)["text"]
        assert "error" in call(c, b, "browser_snapshot", session_id=sid)
        assert c.get(HUMAN + "/human").status_code == 401
        human_login(env, c, "user-a")
        page = c.get(HUMAN + "/human")
        manual = post(c, page, "takeover", session_id=sid, confirm="yes")
        lease = field(manual, "lease_id")
        manual = post(c, manual, "continue", session_id=sid, lease_id=lease)
        assert "Manual control continued" in manual.text
        assert "error" in call(c, a, "browser_session_status")
        before = used(ledger, "user-a")
        for tool in ("browser_snapshot", "browser_screenshot", "browser_form_controls", "browser_session_close"):
            assert "error" in call(c, a, tool, session_id=sid)
        assert "error" in call(c, a, "connector_invoke", connector="browser",
                               tool="browser_snapshot", arguments={"session_id": sid})
        assert used(ledger, "user-a") == before

        frame = post(c, manual, "frame", session_id=sid, lease_id=lease)
        assert frame.status_code == 200
        png = b64decode(re.search(r'data:image/png;base64,([A-Za-z0-9+/=]+)', frame.text)[1])
        assert png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) > 100

        async def coordinates():
            box = await pools[0].get(sid).page.locator("#demo").bounding_box()
            return int(box["x"] + box["width"]/2), int(box["y"] + box["height"]/2)

        # Test-only geometry read; actual interaction uses the human route.
        x, y = c.portal.call(coordinates)
        clicked = post(c, frame, "click", session_id=sid, lease_id=lease, x=str(x), y=str(y))
        typed = post(c, clicked, "text", session_id=sid, lease_id=lease, value=value)
        assert typed.status_code == 200 and value not in typed.text

        async def saved_value(pool, session_id):
            return await pool.get(session_id).page.evaluate("localStorage.getItem('demo')")

        assert c.portal.call(saved_value, pools[0], sid) == value
        saved = post(c, typed, "save", session_id=sid, lease_id=lease, origin=ORIGIN, confirm="yes")
        assert "Encrypted test profile saved" in saved.text and value not in saved.text
        pid = field(saved, "profile_id")
        assert len(store.list_metadata(context("user-a"))) == 1
        assert store.list_metadata(context("user-b")) == []

        closed = post(c, saved, "release", session_id=sid, lease_id=lease, confirm="yes")
        assert closed.status_code == 200
        assert "error" in call(c, a, "browser_snapshot", session_id=sid)
        assert pools[0]._browser is None

        other = call(c, b, "browser_session_create", url=ORIGIN + "/")["session_id"]
        assert c.portal.call(saved_value, pools[1], other) is None
        restored = post(c, closed, "restore", profile_id=pid, origin=ORIGIN, confirm="yes")
        assert restored.status_code == 200, restored.text
        new_sid, new_lease = field(restored, "session_id"), field(restored, "lease_id")
        assert new_sid != sid and c.portal.call(saved_value, pools[2], new_sid) == value
        assert "error" in call(c, a, "browser_snapshot", session_id=new_sid)
        assert "error" in call(c, b, "browser_snapshot", session_id=new_sid)
        ended = post(c, restored, "release", session_id=new_sid, lease_id=new_lease, confirm="yes")
        revoked = post(c, ended, "revoke", profile_id=pid, confirm="yes")
        assert revoked.status_code == 200 and not store.list_metadata(context("user-a"))
        assert call(c, b, "browser_session_close", session_id=other)["closed"]
    assert all(pool._browser is None for pool in pools)


def test_real_browser_native_document_generalist_mission(tmp_path, verifier, keys):
    """Real browser, native DOCX, durable journal and exact MCP checks in one mission."""
    from io import BytesIO
    from uuid import uuid4
    from docx import Document
    from public_artifacts import NativeArtifactEngine
    from test_generalist_missions import step, ref

    ledger = SandboxLedger(tmp_path / "hosted-mission.sqlite", pro_price_mga=25000)
    workspace = SandboxWorkspace(ledger)
    owner = context("user-a")
    workspace.human_grant(owner)
    pools = []
    def factory():
        pool = FixturePool(frozenset({ORIGIN}))
        pools.append(pool)
        return pool

    engine = NativeArtifactEngine(workspace)
    app, _, _ = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), factory, owner_settings=OWNER_CONFIG,
        workspace=workspace, artifacts=engine, generalist=True)
    a, b = issue(keys, "user-a"), issue(keys, "user-b")
    rid = str(uuid4())
    steps = [
        step("open", "browser_session_create", {"url": ORIGIN + "/"}),
        step("inspect", "browser_snapshot", {"session_id": ref("open", "session_id")}, ["open"]),
        step("write", "file_create", {"path": "note.txt", "text": "Synthetic evidence"}),
        step("check", "file_read", {"path": "note.txt", "offset": 0}, ["write"],
             {"sha256": ref("write", "sha256"), "text_characters": 18}),
        step("report", "document_create", {"path": "report.docx", "title": "CI mission",
             "paragraphs": ["Synthetic evidence"]}, ["inspect", "check"]),
        step("verify", "file_info", {"path": "report.docx"}, ["report"],
             {"sha256": ref("report", "sha256"), "text": False}),
        step("close", "browser_session_close", {"session_id": ref("open", "session_id")},
             ["open"], {"closed": True, "ownership_cleanup_pending": False}),
    ]
    args = {"goal": "Inspect a synthetic page and generate a verified report",
            "request_id": rid, "steps": steps}
    try:
        with TestClient(app, base_url=MCP_ORIGIN) as client:
            result = call(client, a, "mission_run", **args)
            assert result["status"] == "completed", result
            assert all(row["status"] == "passed" for row in result["steps"])
            assert call(client, a, "mission_status", mission_id=rid)["status"] == "completed"
            assert "error" in call(client, b, "mission_status", mission_id=rid)
            credits = used(ledger, "user-a")
            assert credits == 6
            assert call(client, a, "mission_run", **args)["replayed"]
            assert used(ledger, "user-a") == credits
        data = workspace.human_download(owner, "report.docx")[1]
        assert Document(BytesIO(data)).paragraphs[0].text == "CI mission"
        assert pools and all(pool._browser is None for pool in pools)
    finally:
        for item in workspace.human_list(owner)["files"]:
            workspace.human_remove(owner, item["path"], item["revision"])
        workspace.human_revoke(owner)


def test_profile_after_service_restart(tmp_path, verifier, keys):
    """In hosted CI, save and restore run in separate processes on a restarted PG."""
    from pathlib import Path
    from postgres_sandbox import PostgresSandboxLedger

    phase = os.environ.get("NANOU_CI_RESTART_PHASE")
    if phase is None:
        # Offline development run: reopen a local database and a fresh ASGI app.
        material = os.urandom(32)

        def database():
            return SandboxLedger(tmp_path / "restart.sqlite", pro_price_mga=25000)
    else:
        assert phase in ("save", "restore")
        base = Path(os.environ["NANOU_CI_RESTART_DIR"]).resolve(strict=True)
        assert base.parent == Path("/tmp") and re.fullmatch(r"nanou-pg-ci\.[A-Za-z0-9]{6}", base.name)
        assert base.stat().st_uid == os.geteuid() and base.stat().st_mode & 0o077 == 0
        assert (base / "socket").resolve(strict=True) == base / "socket"
        assert (base / "socket" / ".s.PGSQL.54572").is_socket()
        material = bytes.fromhex(os.environ["NANOU_CI_SYNTHETIC_MATERIAL"])

        def database():
            return PostgresSandboxLedger(
                f"host={base}/socket port=54572 user=nanou_sandbox_test dbname=nanou_browser_sandbox_restart",
                pro_price_mga=25000)

    value = "synthetic-restart-preference"
    for stage in ([phase] if phase else ["save", "restore"]):
        ledger = database()
        pools = []

        def factory():
            pool = FixturePool(frozenset({ORIGIN}), human_demo_origin=ORIGIN)
            pools.append(pool)
            return pool

        mcp, _, runtime = create_public_mcp_app(
            verifier, SandboxTenantGate(ledger), factory, owner_settings=OWNER_CONFIG)
        sessions = HumanSessions()
        store = SandboxProfileStore(ledger, keys={"restart": material}, active_key="restart",
                                    test_origins=frozenset({ORIGIN}), consent=ProfileConsentRegistry())
        human = create_human_console(runtime, store, sessions, console_origin=HUMAN, demo_origin=ORIGIN)
        app = compose_sandbox_apps(mcp, human, mcp_origin=MCP_ORIGIN, human_origin=HUMAN)
        env = SimpleNamespace(sessions=sessions)
        a = issue(keys, "restart-a", jti=stage)

        with TestClient(app, base_url=MCP_ORIGIN) as c:
            assert call(c, a, "browser_session_status") == {"status": "no_active_session"}
            assert c.get(HUMAN + "/human").status_code == 401
            if stage == "save":
                assert not store.list_metadata(context("restart-a"))
                sid = call(c, a, "browser_session_create", url=ORIGIN + "/")["session_id"]
                human_login(env, c, "restart-a")
                manual = post(c, c.get(HUMAN + "/human"), "takeover", session_id=sid, confirm="yes")
                lease = field(manual, "lease_id")

                async def focus():
                    await pools[0].get(sid).page.locator("#demo").focus()

                c.portal.call(focus)
                typed = post(c, manual, "text", session_id=sid, lease_id=lease, value=value)
                saved = post(c, typed, "save", session_id=sid, lease_id=lease, origin=ORIGIN, confirm="yes")
                assert saved.status_code == 200 and value not in saved.text
                assert len(store.list_metadata(context("restart-a"))) == 1
                # Exit with a live lease. The ASGI shutdown must destroy the browser.
            else:
                record, = store.list_metadata(context("restart-a"))
                pid = record["profile_id"]
                human_login(env, c, "restart-b")
                page = c.get(HUMAN + "/human")
                assert pid not in page.text and not store.list_metadata(context("restart-b"))
                # No restore form exists for a user without profiles. Verify
                # that the internal restore operation independently denies it.
                assert 'value="restore"' not in page.text
                with pytest.raises(ValueError, match="Profile unavailable"):
                    c.portal.call(runtime.human_restore, context("restart-b"), pid, ORIGIN, store)
                assert not pools
                human_login(env, c, "restart-a")
                page = c.get(HUMAN + "/human")
                assert field(page, "profile_id") == pid and value not in page.text
                restored = post(c, page, "restore", profile_id=pid, origin=ORIGIN, confirm="yes")
                assert restored.status_code == 200 and value not in restored.text
                sid, lease = field(restored, "session_id"), field(restored, "lease_id")

                async def preference():
                    return await pools[0].get(sid).page.evaluate("localStorage.getItem('demo')")

                assert c.portal.call(preference) == value
                assert "error" in call(c, a, "browser_session_status")
                closed = post(c, restored, "release", session_id=sid, lease_id=lease, confirm="yes")
                revoked = post(c, closed, "revoke", profile_id=pid, confirm="yes")
                assert revoked.status_code == 200 and not store.list_metadata(context("restart-a"))
                assert 'value="restore"' not in revoked.text
                with pytest.raises(ValueError, match="Profile unavailable"):
                    c.portal.call(runtime.human_restore, context("restart-a"), pid, ORIGIN, store)
                assert len(pools) == 1
        assert pools and all(pool._browser is None for pool in pools)


def test_mcp_recovers_after_page_close_and_browser_exit(tmp_path, verifier, keys):
    """Distinguish an offline page from a lost browser using real Chromium."""
    ledger = SandboxLedger(tmp_path / "lost-page.sqlite", pro_price_mga=25000)
    pools = []

    def factory():
        pool = FixturePool(frozenset({ORIGIN}))
        pools.append(pool)
        return pool

    app, _, runtime = create_public_mcp_app(
        verifier, SandboxTenantGate(ledger), factory, owner_settings=OWNER_CONFIG, max_accounts=1)
    actor = issue(keys, "recovery-user")
    with TestClient(app, base_url=MCP_ORIGIN) as client:
        for index, event in enumerate(("page", "browser"), start=1):
            sid = call(client, actor, "browser_session_create", url=ORIGIN + "/")["session_id"]
            pool = pools[-1]
            page = pool.get(sid).page
            client.portal.call(page.context.set_offline, True)
            assert call(client, actor, "browser_session_status") == {"session_id": sid, "status": "connected"}
            client.portal.call(page.context.set_offline, False)
            assert "Synthetic browser validation" in call(client, actor, "browser_snapshot", session_id=sid)["text"]
            before = used(ledger, "recovery-user")
            client.portal.call(page.close if event == "page" else pool._browser.close)
            assert call(client, actor, "browser_session_status") == {"status": "no_active_session"}
            assert not runtime._slots and len(pools) == index
            assert used(ledger, "recovery-user") == before
            assert "error" in call(client, actor, "browser_session_status", session_id=sid)
