"""Dedicated, restricted browser adapter for non-production sandbox testing.

This is NOT a substitute for container isolation, firewall/DNS egress policy,
anti-abuse controls or a real Chromium security review.
"""
from __future__ import annotations

import asyncio
import os
import time
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import async_playwright
from server import BrowserPool, BrowserSession, _assert_public_url, _host_is_public
from profile_vault import _serialize_state


def _origin(url: str) -> str:
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Only approved HTTPS sandbox origins are permitted.")
    return "https://" + p.hostname


class PublicBrowserPool(BrowserPool):
    def __init__(self, approved_origins: frozenset[str], *, human_demo_origin: str | None = None):
        super().__init__()
        if not approved_origins or len(approved_origins) > 8:
            raise ValueError("Configure a small explicit test-origin allowlist.")
        if any(_origin(x) != x for x in approved_origins):
            raise ValueError("Use exact canonical HTTPS origins.")
        self.approved_origins = approved_origins
        if human_demo_origin is not None and approved_origins != frozenset({human_demo_origin}):
            raise ValueError("Human demo requires a single dedicated synthetic test origin.")
        self.human_demo_origin = human_demo_origin
        self._crashed_session: str | None = None

    def session_lost(self, session_id: str) -> bool:
        """Only definitive local lifecycle events, never a navigation failure."""
        session = self._sessions.get(session_id)
        return session is not None and (
            session_id == self._crashed_session or session.page.is_closed()
            or (self._browser is not None and not self._browser.is_connected())
        )

    async def _approved_url(self, url):
        if _origin(url) not in self.approved_origins:
            raise ValueError("Destination is not an approved sandbox origin.")
        return await _assert_public_url(url)

    async def _guard_route(self, route):
        url = route.request.url
        try:
            p = urlsplit(url)
            allowed = (_origin(url) in self.approved_origins and
                       await _host_is_public(p.hostname))
        except (ValueError, TypeError):
            allowed = False
        if allowed:
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    async def create(self, url):
        return await self._create(url)

    async def restore_demo(self, origin, state):
        if self.human_demo_origin is None or origin != self.human_demo_origin:
            raise ValueError("Synthetic manual profile mode is disabled.")
        _serialize_state(state, origin)
        return await self._create(origin + "/", storage_state=state)

    async def _create(self, url, *, storage_state=None):
        # Do not attach to a shared desktop/CDP endpoint or launch --no-sandbox.
        if os.name != "posix" or os.geteuid() == 0 or os.environ.get("NANOU_BROWSER_CDP_URL"):
            raise RuntimeError("A dedicated non-root, sandbox-enabled Chromium worker is required.")
        normalized = await self._approved_url(url)
        if self._playwright is not None or self._sessions:
            raise RuntimeError("A public sandbox pool supports one browser context.")
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=True, chromium_sandbox=True, timeout=12000,
        )
        context = await self._browser.new_context(
            viewport={"width": 1280, "height": 800},
            accept_downloads=False, service_workers="block",
            **({"storage_state": storage_state} if storage_state is not None else {}),
        )
        await context.route("**/*", self._guard_route)

        async def reject_websocket(ws):
            await ws.close(code=1008, reason="WebSockets disabled in sandbox.")

        await context.route_web_socket("**/*", reject_websocket)
        page = await context.new_page()

        async def close_extra_page(extra):
            if extra is not page:
                await extra.close(run_before_unload=False)

        context.on("page", close_extra_page)
        session_id = str(uuid4())
        session = BrowserSession(session_id=session_id, context=context, page=page)
        self._sessions[session_id] = session

        def mark_crashed(_page):
            self._crashed_session = session_id

        page.once("crash", mark_crashed)
        await page.goto(normalized, wait_until="domcontentloaded", timeout=16000)
        session.last_used_at = time.time()
        return session

    async def navigate(self, session_id, url):
        normalized = await self._approved_url(url)
        return await super().navigate(session_id, normalized)

    def _require_demo_page(self, session):
        if self.human_demo_origin is None or _origin(session.page.url) != self.human_demo_origin:
            raise ValueError("Synthetic manual profile mode is unavailable.")

    async def demo_frame(self, session_id):
        session = self.get(session_id)
        async with session.lock:
            self._require_demo_page(session)
            return await session.page.screenshot(type="png", full_page=False, timeout=8000)

    async def demo_input(self, session_id, action, value):
        # Internal human-side only. Runtime validates action/value and lease.
        session = self.get(session_id)
        async with session.lock:
            self._require_demo_page(session)
            if action == "click":
                await session.page.mouse.click(*value)
            elif action == "text":
                await session.page.keyboard.insert_text(value)
            elif action == "key":
                await session.page.keyboard.press(value)
            else:
                raise ValueError("Unknown demo input.")
            self._require_demo_page(session)

    async def capture_demo(self, session_id, origin):
        session = self.get(session_id)
        async with session.lock:
            self._require_demo_page(session)
            if origin != self.human_demo_origin:
                raise ValueError("Demo origin mismatch.")
            state = await session.context.storage_state(indexed_db=False)
            self._require_demo_page(session)
            _serialize_state(state, origin)
            return state

    async def close_all(self):
        # Unlike the owner preview's best-effort cleanup, propagate uncertain
        # closure so the public runtime can quarantine this slot.
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self._sessions.clear()
