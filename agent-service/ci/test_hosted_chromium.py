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
