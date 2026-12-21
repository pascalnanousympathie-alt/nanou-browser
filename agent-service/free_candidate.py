"""Isolated Free release candidate. No owner fallback, no public test trigger."""
import asyncio
import os
import time
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory

from psycopg.conninfo import conninfo_to_dict
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import neon_qa as qa
import free_checkpoints as profiles
from postgres_sandbox import PostgresSandboxLedger
from public_browser_pool import PublicBrowserPool

ORIGINS = frozenset({"https://example.org", "https://example.com"})
PAGES = frozenset(origin + "/" for origin in ORIGINS)


_startup = asyncio.Lock()


class ReadOnlyPool(PublicBrowserPool):
    def __init__(self):
        super().__init__(ORIGINS)
        self.phase = "startup"

    async def create(self, url):
        # Limit CPU spikes while keeping already opened sessions independent.
        async with _startup:
            restore = profiles._restore.get()
            if restore is None:
                return await super().create(url)
            ctx = profiles.PRINCIPAL.get()
            if not ctx or restore[0] != ctx.account or restore[1]["url"] != url:
                raise ValueError("Profile unavailable")
            return await self._create(url, storage_state=restore[1]["storage"])

    async def _approved_url(self, url):
        if url not in PAGES:
            raise ValueError("Use https://example.org/ or https://example.com/")
        self.phase = "dns"
        normalized = await super()._approved_url(url)
        self.phase = "launch"
        return normalized

    async def _guard_route(self, route):
        request = route.request
        if (request.method != "GET" or request.resource_type != "document"
                or request.url not in PAGES or request.redirected_from is not None):
            return await route.abort("blockedbyclient")
        # Never let Chromium follow redirects outside the route interception.
        try:
            await self._approved_url(request.url)
            self.phase = "https"
            response = await route.fetch(max_redirects=0, timeout=10000)
            self.phase = "response"
            if response.status == 200 and response.headers.get("content-type", "").startswith("text/html"):
                self.phase = "render"
                body = await response.body()
                self.expected_body = b"example domain" in body.lower()
                return await route.fulfill(status=200, body=body, headers={
                    "content-type": "text/html; charset=utf-8",
                    "content-security-policy": "default-src 'none'; base-uri 'none'; form-action 'none'",
                    "referrer-policy": "no-referrer",
                })
        except Exception:
            pass
        await route.abort("blockedbyclient")


async def check(url):
    pool = ReadOnlyPool()
    try:
        session = await pool.create(url)
        pool.phase = "snapshot"
        snapshot = await pool.snapshot(session.session_id)
        if snapshot["url"] != url:
            return "url-mismatch"
        if not getattr(pool, "expected_body", False):
            return "unexpected-https-body"
        if not snapshot["text"].strip():
            return "empty-page"
        visible = " ".join(snapshot["text"].split()).casefold()
        if snapshot["title"].strip().casefold() != "example domain":
            return "unexpected-title"
        if "this domain is for use in documentation examples" not in visible:
            return "unexpected-page"
        return True
    except Exception:
        return pool.phase
    finally:
        await pool.close_all()


def probe_app():
    result = {"mode": "probe", "chromium": "starting", "mcp": False}

    async def run():
        start = time.monotonic()
        try:
            outcomes = await asyncio.wait_for(asyncio.gather(
                *(check(url) for url in sorted(PAGES)), return_exceptions=True), 50)
            count = sum(value is True for value in outcomes)
            result.update(completed=count, chromium="passed" if count == 2 else "failed",
                          checks=["ok" if x is True else x if type(x) is str else "cleanup"
                                  for x in outcomes])
        except asyncio.TimeoutError:
            result.update(chromium="timeout")
        finally:
            result.update(elapsed_ms=round((time.monotonic() - start) * 1000))

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def health(request):
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    return Starlette(routes=[Route("/healthz", health)], lifespan=lifespan)


class FreeLedger(PostgresSandboxLedger):
    """Use only pre-provisioned Free tables, never bootstrap billing."""
    def __init__(self, dsn):
        self._dsn = dsn
        with self._connection() as db:
            for table in ("accounts", "monthly_usage", "quota_admins", "sandbox_resource_ownership"):
                db.execute(f"SELECT 1 FROM {table} LIMIT 0")


class FreeGate(qa.SandboxTenantGate):
    def __init__(self, ledger):
        if not isinstance(ledger, FreeLedger):
            raise TypeError("Free ledger required")
        self.ledger = ledger  # No runtime CREATE privilege.


def ledger_for(dsn):
    try:
        config = conninfo_to_dict(dsn)
    except Exception:
        raise ValueError("Invalid candidate database configuration") from None
    if (config.get("dbname") != "nanou_browser_sandbox_free_rc"
            or config.get("user") != "nanou_free_rc"
            or config.get("sslmode") != "verify-full"
            or not config.get("host", "").endswith(".neon.tech") or "," in config["host"]
            or set(config) - {"host", "port", "dbname", "user", "password", "sslmode", "sslrootcert"}):
        raise ValueError("Dedicated TLS candidate database required")
    return FreeLedger(dsn)


def create_app():
    env = os.environ
    if (os.name != "posix" or os.geteuid() == 0 or env.get("DATABASE_URL")
            or env.get("NANOU_BROWSER_CDP_URL") or any(env.get(k) for k in qa.OWNER_ONLY_ENV)
            or any(k.startswith(qa.BILLING_ENV_PREFIXES + ("NANOU_PUBLIC_", "NANOU_PRIVATE_", "NANOU_CREDENTIAL_"))
                   and v for k, v in env.items())):
        raise RuntimeError("Clean isolated worker required")
    if env.get("NANOU_RC_MODE") == "probe":
        return probe_app()
    if env.get("NANOU_RC_MODE") != "restricted" or env.get("RENDER_EXTERNAL_URL") != "https://nanou-browser-oauth-qa-rc1.onrender.com":
        raise RuntimeError("Unknown candidate environment")
    pins = frozenset(env["NANOU_QA_ACCOUNTS"].split(","))
    if len(pins) != 2:
        raise RuntimeError("Two distinct QA accounts required")
    pilot = qa.Pilot(env["NANOU_QA_ISSUER"], env["RENDER_EXTERNAL_URL"], env.get("NANOU_QA_CLIENT", qa.CHATGPT), pins)
    ledger = ledger_for(env["NANOU_RC_DATABASE"])
    store = profiles.Checkpoints(ledger, bytes.fromhex(env["NANOU_RC_KEY"]), PAGES)
    store.purge()
    mcp, sdk, runtime = qa.create_public_mcp_app(qa.NeonPilotVerifier(pilot), FreeGate(ledger),
                                        ReadOnlyPool, max_accounts=2, idle_seconds=300)
    profiles.register(sdk, runtime, store)
    app = qa.PilotApp(pilot, mcp, TemporaryDirectory(prefix="free-rc-"))
    import free_rc_check
    result = free_rc_check.install(mcp.inner, runtime, store, PAGES)
    return free_rc_check.guarded(app, result)
