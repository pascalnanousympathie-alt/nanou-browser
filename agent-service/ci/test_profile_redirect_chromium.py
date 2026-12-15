"""Real Chromium redirect regression, with two isolated loopback fixtures."""
import asyncio
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from threading import Thread

import pytest
from playwright.async_api import Error, async_playwright

from profile_redirect_guard import fulfill_without_redirects


def test_profile_http_redirect_never_reaches_second_origin():
    hits = Counter()
    other_origin = ""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits[(self.server.server_port, self.path)] += 1
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", other_origin + "/must-not-arrive")
                self.end_headers()
                return
            if self.path == "/same-redirect":
                self.send_response(307)
                self.send_header("Location", "/must-not-arrive")
                self.end_headers()
                return
            if self.path == "/page":
                body = b'<title>Profile test</title><img src="/redirect">'
            else:
                body = b'<title>Profile test</title><p>Ordinary response</p>'
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    source = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    target = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    origin = f"http://127.0.0.1:{source.server_port}"
    other_origin = f"http://127.0.0.1:{target.server_port}"
    threads = [Thread(target=s.serve_forever, daemon=True) for s in (source, target)]
    for thread in threads:
        thread.start()

    async def run():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                headless=True, executable_path=os.environ.get("NANOU_QA_CHROMIUM_EXECUTABLE") or None
            )
            try:
                context = await browser.new_context(service_workers="block")
                async def guarded(route):
                    if not route.request.url.startswith(origin + "/"):
                        await route.abort("blockedbyclient")
                        return
                    await fulfill_without_redirects(route)
                await context.route("**/*", guarded)
                # A deliberately aborted navigation can leave a pending Chromium
                # error-page navigation. Close that page before the next case.
                for path in ("/redirect", "/same-redirect"):
                    blocked_page = await context.new_page()
                    try:
                        with pytest.raises(Error, match="ERR_BLOCKED_BY_CLIENT"):
                            await blocked_page.goto(origin + path, timeout=15000)
                    finally:
                        await blocked_page.close()

                page = await context.new_page()
                await page.goto(origin + "/page", wait_until="load", timeout=15000)
                assert await page.title() == "Profile test"
                await page.goto(origin + "/ok", wait_until="load", timeout=15000)
                assert await page.locator("p").inner_text() == "Ordinary response"
                assert hits[(source.server_port, "/redirect")] == 2
                assert hits[(source.server_port, "/same-redirect")] == 1
                assert not any(port == target.server_port or path == "/must-not-arrive"
                               for port, path in hits)
            finally:
                await browser.close()

    try:
        asyncio.run(run())
    finally:
        for fixture in (source, target):
            fixture.shutdown()
            fixture.server_close()
        for thread in threads:
            thread.join(timeout=2)
