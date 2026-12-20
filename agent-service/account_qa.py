"""Bounded QA using a pre-existing isolated Chromium process. No external requests."""
from datetime import datetime, timezone, timedelta
from uuid import uuid4

import httpx
from account_site import website
from sandbox_account import install, dashboard, receipt

WEB = "https://portal.fixture.invalid"


def require(ok):
    if not ok:
        raise ValueError("Account fixture failed.")


def fixture_purchase(ledger, actor, now):
    order = ledger.create_intent(actor.account, str(uuid4()), "MVOLA", now)
    ref = order["reference"]
    ledger.claim_sandbox_checkout(actor.account, ref, now)
    bound = dict(isTestMode=True, merchantPaymentReference=ref, notificationToken=str(uuid4()),
                 amount=order["amount_mga"], currency="MGA", paymentMethod="MVOLA",
                 linkStatus="ACTIVE", paymentStatus=None)
    ledger.bind_sandbox_readback(actor.account, ref, bound)
    paid = dict(bound, linkStatus="PAID", paymentStatus="SUCCESS", papiPaymentReference=str(uuid4()))
    activation = ledger._reconcile_authenticated_sandbox(actor.account, ref, paid, now)
    require(activation["plan"] == "pro" and not activation["duplicate"])
    duplicate = ledger._reconcile_authenticated_sandbox(actor.account, ref, paid, now)
    require(duplicate["duplicate"] and duplicate["pro_until"] == activation["pro_until"])
    return ref


async def account_ui_check(browser, ledger, a, b):
    install(ledger)
    now = datetime.now(timezone.utc)
    require(dashboard(ledger, a, now)["usage"]["plan"] == "free")
    ref = fixture_purchase(ledger, a, now)
    require(receipt(ledger, a, ref)["sandbox"])
    require(dashboard(ledger, b, now)["history"] == [])
    require(ledger.usage(b.account, now)["plan"] == "free")
    require(ledger.usage(a.account, now+timedelta(days=30))["plan"] == "free")

    async def resolve(request):
        return a

    ctx = await browser.new_context(service_workers="block", accept_downloads=False)
    try:
        portal = website(ledger, resolve, WEB)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=portal),
                                     base_url=WEB, trust_env=False) as client:
            async def local(route):
                request = route.request
                if not request.url.startswith(WEB + "/"):
                    await route.abort()
                    return
                response = await client.request(request.method, request.url,
                    headers={k:v for k,v in request.headers.items() if k in
                             ("origin","content-type","x-nanou-web")},content=request.post_data_buffer)
                await route.fulfill(status=response.status_code, body=response.content,
                                    headers=dict(response.headers))
            await ctx.route("**/*",local)
            page = await ctx.new_page()
            page.set_default_timeout(7000)
            await page.add_init_script("""window.mockEvents={};window.calls=[];
                window.ethereum={on:(k,f)=>mockEvents[k]=f,removeListener:k=>delete mockEvents[k],
                request:async ({method})=>{calls.push(method);
                  if(method==='eth_chainId')return '0xaa36a7';
                  if(method==='eth_requestAccounts')return ['0x'+'1'.repeat(40)];
                  throw Error('not permitted');}};""")
            await page.goto(WEB + "/")
            await page.locator("#account").wait_for(state="visible")
            require("PRO" in await page.locator("#plan").inner_text())
            require(await page.locator("#checkout").is_disabled())
            for width in (360,1280):
                await page.set_viewport_size({"width":width,"height":780})
                require(await page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            await page.locator("#connect").click()
            await page.locator("#disconnect").wait_for(state="visible")
            require(await page.evaluate("window.calls") ==
                    ["eth_chainId","eth_requestAccounts","eth_chainId"])
            await page.evaluate("mockEvents.chainChanged('0x1')")
            require(await page.locator("#disconnect").is_hidden())
            await page.locator("#support").click()
            await page.locator("#requests").get_by_text("1 fangatahana").wait_for()
            require(len(dashboard(ledger, a, now)["requests"]) == 1)
            require(not dashboard(ledger, b, now)["requests"])
    finally:
        await ctx.close()
