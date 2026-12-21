"""Offline account-switch regression. Run with the pinned, bundled QA UI.

From agent-service/neon_qa_ui run npm ci --ignore-scripts, then
node_modules/.bin/esbuild login.js --bundle --minify --platform=browser --outfile=qa-login.js
and python ../ci/check_qa_consent.py. The browser must have Playwright Chromium installed.
All HTTP requests are intercepted. No real mailbox or authorization is used.
"""

from pathlib import Path
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import sync_playwright

UI = Path(__file__).resolve().parents[1] / "neon_qa_ui"
base = "https://qa.example.invalid"
cfg = {
    "issuer": "https://ep-test.neonauth.c-1.us-west-2.aws.neon.tech/nanou_qa_auth/auth",
    "client": "https://chatgpt.com/oauth/client.json",
    "resource": base + "/mcp",
}
q = {
    "client_id": cfg["client"],
    "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
    "resource": cfg["resource"],
    "scope": "openid email offline_access",
    "sig": "fixture",
}


def handle(r):
    global active
    path = urlsplit(r.request.url).path
    hdr = {
        "Access-Control-Allow-Origin": base,
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Headers": r.request.headers.get(
            "access-control-request-headers", "*"
        ),
        "Access-Control-Allow-Methods": "GET,OPTIONS,POST",
    }
    if r.request.method == "OPTIONS":
        return r.fulfill(status=204, headers=hdr)
    if path.endswith("/qa-login.js"):
        return r.fulfill(path=UI / "qa-login.js", content_type="application/javascript")
    if path in ["/", "/auth/login", "/auth/consent"]:
        return r.fulfill(path=UI / "login.html", content_type="text/html")
    if path == "/auth/config":
        return r.fulfill(json=cfg)
    if path.endswith("/oauth2/public-client"):
        return r.fulfill(
            json={
                "client_id": cfg["client"],
                "client_name": "ChatGPT",
                "redirect_uris": [],
            },
            headers=hdr,
        )
    if path.endswith("/oauth2/consent"):
        counts.append("consent")
        return r.fulfill(
            json={"redirect": True, "url": base + "/complete"}, headers=hdr
        )
    if path == "/complete":
        return r.fulfill(body="Done")
    if path.endswith("/get-session"):
        if not active:
            return r.fulfill(body="null", content_type="application/json", headers=hdr)
        return r.fulfill(
            json={
                "user": {
                    "id": active,
                    "email": active + "@test.invalid",
                    "emailVerified": True,
                },
                "session": {
                    "id": "session-" + active,
                    "expiresAt": "2040-01-01T00:00:00Z",
                },
            },
            headers=hdr,
        )
    if path.endswith("/email-otp/send-verification-otp"):
        counts.append("send")
        return r.fulfill(json={"success": True}, headers=hdr)
    if path.endswith("/sign-in/email-otp"):
        counts.append("attempt")
        if mode == "switch":
            active = "bob"
        if mode == "normal":
            active = "alice"
            return r.fulfill(
                json={"redirect": True, "url": base + "/auth/consent?" + urlencode(q)},
                headers=hdr,
            )
        return r.fulfill(json={"user": {"id": "bob"}}, headers=hdr)
    counts.append("unexpected")
    r.abort()


def check():
    global active, mode, counts
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for width in [360, 1280]:
            counts = []
            mode = "switch"
            active = "alice"
            page = browser.new_page(
                service_workers="block", viewport={"width": width, "height": 700}
            )
            page.set_default_timeout(4500)
            page.route("**/*", handle)
            page.goto(base + "/?" + urlencode(q))
            page.get_by_text("Tsy azo tohizana", exact=False).wait_for()
            assert page.locator("#switch").is_hidden()
            page.goto(base + "/auth/consent?" + urlencode(q))
            page.locator("#allow").wait_for()
            page.click("#switch")
            page.wait_for_url(base + "/")
            page.click("#switch")
            page.fill("#email", "alice@test.invalid")
            page.click("#sendCode")
            page.get_by_text("Efa misokatra", exact=False).wait_for()
            assert not counts
            page.fill("#email", "bob@test.invalid")
            page.click("#sendCode")
            page.fill("#otp", "synthetic")
            page.click("#verify")
            page.get_by_text("Voamarina ny kaonty QA", exact=True).wait_for()
            assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
            assert counts == ["send", "attempt"]
            assert not page.locator("#otp").input_value()
            assert page.locator("#allow").is_hidden()
            print("PASS", width, "switch without signout, duplicate or grant")
            page.goto(base + "/auth/consent?" + urlencode(q))
            page.locator("#allow").wait_for()
            active = "alice"
            page.click("#allow")
            page.get_by_text("Niova ny session", exact=False).wait_for()
            assert "consent" not in counts
            print("PASS", width, "old consent refused after account changed")
            mode = "stale"
            page.goto(base + "/")
            page.click("#switch")
            page.fill("#email", "bob@test.invalid")
            page.click("#sendCode")
            page.fill("#otp", "synthetic")
            page.click("#verify")
            page.get_by_text("Tsy voamarina ilay kaonty vaovao", exact=False).wait_for()
            print("PASS", width, "wrong session fails closed")
            mode = "normal"
            active = None
            counts = []
            page.goto(base + "/auth/login?" + urlencode(q))
            page.fill("#email", "alice@test.invalid")
            page.click("#sendCode")
            page.fill("#otp", "synthetic")
            page.click("#verify")
            page.locator("#allow").wait_for()
            assert counts == ["send", "attempt"]
            page.click("#allow")
            page.wait_for_url(base + "/complete")
            assert counts == ["send", "attempt", "consent"]
            print("PASS", width, "explicit approval for same account")
            page.close()
        browser.close()


if __name__ == "__main__":
    check()
