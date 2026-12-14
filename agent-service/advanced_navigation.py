"""Bounded, session-local advanced navigation for the owner preview.

No raw CDP, script execution, coordinate clicks, or cross-context tab access.
Public multi-tenant activation still requires the separate launch gates.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit
from uuid import uuid4
from memory_profile import low_memory_mode

MAX_EXPLICIT_TABS = 2 if low_memory_mode() else 4
MAX_TEXT_SCAN = 12000


class AdvancedNavigation:
    def __init__(self, pool, assert_public_url, revoke_approval):
        self.pool = pool
        self.assert_public_url = assert_public_url
        self.revoke_approval = revoke_approval

    @staticmethod
    def _tabs(session):
        # Only pages explicitly managed by this session. Never discover or
        # attach to arbitrary pages from the browser/CDP connection.
        tabs = session.managed_tabs
        for tab_id, page in list(tabs.items()):
            if page.is_closed():
                del tabs[tab_id]
        if not session.page.is_closed() and not any(page is session.page for page in tabs.values()):
            tabs[str(uuid4())] = session.page
        return tabs

    def _active_session(self, session_id, session):
        # close() removes the session before releasing its context.
        if self.pool.get(session_id) is not session:
            raise ValueError("Browser session unavailable.")

    @staticmethod
    def _page_for(tabs, tab_id):
        if not isinstance(tab_id, str) or tab_id not in tabs:
            raise ValueError("Unknown or closed tab in this session.")
        return tabs[tab_id]

    @staticmethod
    def _display_url(page):
        parts = urlsplit(page.url)
        # Tab metadata excludes query strings and fragments.
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return ""
        host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
        try:
            if parts.port is not None:
                host += f":{parts.port}"
        except ValueError:
            return ""
        return parts._replace(netloc=host, query="", fragment="").geturl()[:2048]

    async def _describe(self, session_id, session):
        tabs = self._tabs(session)
        result = []
        for tab_id, page in tabs.items():
            try:
                title = (await asyncio.wait_for(page.title(), timeout=2))[:200]
            except Exception:
                title = ""
            result.append({"tab_id": tab_id, "url": self._display_url(page),
                           "title": title, "active": page is session.page})
        return {"session_id": session_id, "tabs": result, "max_explicit_tabs": MAX_EXPLICIT_TABS}

    async def list_tabs(self, session_id):
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            return await self._describe(session_id, session)

    async def create_tab(self, session_id, url):
        normalized = await self.assert_public_url(url)
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            tabs = self._tabs(session)
            # Count unmanaged popups too, so an explicitly created tab cannot
            # increase an already over-cap browser context.
            if len(tabs) >= MAX_EXPLICIT_TABS or len(session.context.pages) >= MAX_EXPLICIT_TABS:
                raise ValueError("Tab limit reached. Close a managed tab or the session.")
            page = None
            try:
                async with asyncio.timeout(25):
                    page = await session.context.new_page()
                    await page.goto(normalized, wait_until="domcontentloaded", timeout=16000)
                    if page.is_closed():
                        raise ValueError("New tab closed before navigation completed.")
                    self._active_session(session_id, session)
                    await page.bring_to_front()
            except BaseException:
                if page is not None:
                    try:
                        await asyncio.wait_for(page.close(), timeout=3)
                    except BaseException:
                        pass
                raise
            tab_id = str(uuid4())
            tabs[tab_id] = page
            self.revoke_approval(session_id)
            session.page = page
            return {"session_id": session_id, "tab_id": tab_id, "active": True,
                    "url": self._display_url(page)}

    async def switch_tab(self, session_id, tab_id):
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            page = self._page_for(self._tabs(session), tab_id)
            await asyncio.wait_for(page.bring_to_front(), timeout=3)
            self._active_session(session_id, session)
            self.revoke_approval(session_id)
            session.page = page
            return {"session_id": session_id, "tab_id": tab_id, "active": True,
                    "url": self._display_url(page)}

    async def close_tab(self, session_id, tab_id):
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            tabs = self._tabs(session)
            page = self._page_for(tabs, tab_id)
            if len(tabs) < 2:
                raise ValueError("Close the browser session instead of its last managed tab.")
            was_active = page is session.page
            self.revoke_approval(session_id)
            await asyncio.wait_for(page.close(run_before_unload=False), timeout=5)
            tabs.pop(tab_id, None)
            if was_active:
                replacement = next((p for p in tabs.values() if not p.is_closed()), None)
                if replacement is not None:
                    session.page = replacement
            return {"session_id": session_id, "tab_id": tab_id, "closed": True,
                    "active_tab_id": next((key for key, p in tabs.items()
                                           if p is session.page and not p.is_closed()), None)}

    async def reload_get(self, session_id):
        """Fresh GET-style navigation, not Playwright reload of possible POST history."""
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            normalized = await self.assert_public_url(session.page.url)
            self.revoke_approval(session_id)
            await session.page.goto(normalized, wait_until="domcontentloaded", timeout=16000)
            return {"session_id": session_id, "url": self._display_url(session.page),
                    "navigation": "fresh_get"}

    async def find_text(self, session_id, query):
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("Search text must contain 1 to 200 characters.")
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            text = await session.page.locator("body").inner_text(timeout=5000)
            bounded = text[:MAX_TEXT_SCAN]
            # Return a bounded literal count, not arbitrary executable selectors.
            return {"session_id": session_id, "matches": bounded.lower().count(query.lower()),
                    "scanned_characters": len(bounded), "truncated": len(text) > MAX_TEXT_SCAN}

    async def resize(self, session_id, width, height):
        if type(width) is not int or type(height) is not int or not 320 <= width <= 1920 or not 240 <= height <= 1200:
            raise ValueError("Viewport must be 320-1920 by 240-1200 pixels.")
        session = self.pool.get(session_id)
        async with session.lock:
            self._active_session(session_id, session)
            await asyncio.wait_for(session.page.set_viewport_size({"width": width, "height": height}), timeout=5)
            return {"session_id": session_id, "width": width, "height": height}
