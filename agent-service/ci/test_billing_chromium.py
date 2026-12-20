"""Opt-in browser check. Only intercepted synthetic requests in a disposable DB.
Run with agent-service and agent-service/tests on PYTHONPATH."""
from playwright.sync_api import sync_playwright, expect
import pytest
from tenant_policy import TenantContext
from test_papi_live import service


@pytest.mark.parametrize("width",[360,1280])
def test_portal_in_browser(service, width):
    state, who, post = service
    origin = "https://orders.example.org"
    web = post.web
    assert web.get("/billing/").status_code == 401
    who[0] = TenantContext("a"*64)
    blocked = []

    def portal(route):
        req = route.request
        if not req.url.startswith(origin + "/billing/"):
            blocked.append("external request")
            return route.abort()
        resp = web.request(req.method, req.url, content=req.post_data_buffer,
                           headers={k:v for k,v in req.headers.items()
                                    if k in ("content-type","origin")})
        return route.fulfill(status=resp.status_code, body=resp.content, headers=dict(resp.headers))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width":width,"height":820},service_workers="block")
        page.route("**/*",portal)
        page.goto(origin+"/billing/")
        expect(page.locator("#plan")).to_have_text("Free")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        expect(page.locator("#create")).to_be_disabled()
        page.locator("#consent").check()
        page.locator("#create").click()
        expect(page.locator("#pay")).to_be_visible()
        assert state["posts"]==1
        page.reload()
        expect(page.locator("#existing")).to_be_visible()
        page.locator(".row button").click()
        expect(page.locator("#pay")).to_be_visible()
        record = next(iter(state["orders"].values()))
        record.update(paymentStatus="PENDING")
        page.locator(".row button").click()
        expect(page.locator("#notice")).to_contain_text("Aza mandoa fanindroany")
        expect(page.locator("#pay")).to_be_hidden()
        record.update(linkStatus="PAID", paymentStatus="SUCCESS", paymentMethod="MVOLA",
                      papiPaymentReference="29c49544-9f0e-45f9-b878-336458857131")
        page.locator(".row button").click()
        expect(page.locator("#plan")).to_have_text("PRO")
        expect(page.locator(".row")).to_contain_text("Voaloa")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        who[0] = TenantContext("b"*64)
        page.locator("#refresh").click()
        expect(page.locator("#plan")).to_have_text("Free")
        expect(page.locator("#rows")).to_have_text("Tsy mbola misy commande.")
        who[0] = None
        page.locator("#refresh").click()
        expect(page.locator("#content")).to_be_hidden()
        expect(page.locator("#notice")).to_contain_text("Midira indray")
        assert not blocked and state["posts"]==1
        browser.close()
