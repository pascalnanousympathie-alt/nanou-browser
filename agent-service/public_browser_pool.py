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


def _origin(url: str) -> str:
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Only approved HTTPS sandbox origins are permitted.")
    return "https://" + p.hostname


class PublicBrowserPool(BrowserPool):
    def __init__(self, approved_origins: frozenset[str]):
        super().__init__()
        if not approved_origins or len(approved_origins) > 8:
            raise ValueError("Configure a small explicit test-origin allowlist.")
        if any(_origin(x) != x for x in approved_origins):
            raise ValueError("Use exact canonical HTTPS origins.")
        self.approved_origins = approved_origins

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
        await page.goto(normalized, wait_until="domcontentloaded", timeout=16000)
        session.last_used_at = time.time()
        return session

    async def navigate(self, session_id, url):
        normalized = await self._approved_url(url)
        return await super().navigate(session_id, normalized)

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
