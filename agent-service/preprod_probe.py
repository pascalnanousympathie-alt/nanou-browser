"""Startup-only preproduction checks. No MCP, control, credentials or accounts on HTTP."""
import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

import psycopg
from commercial_store import SandboxLedger, account_id
from datetime import UTC, datetime
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from preprod_mcp_check import ISSUER, fixture_mcp
from preprod_storage import (
    EndpointMismatch,
    IdentityMismatch,
    ScopedProfileLedger,
    check_connection,
    connection_options,
)
from profile_consent import ProfileConsentRegistry
from profile_vault import _serialize_state
from public_browser_pool import PublicBrowserPool
from public_profile_store import SandboxProfileStore
from public_runtime import PRINCIPAL
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from tenant_policy import SandboxTenantGate, TenantContext

ORIGIN = "https://example.org"
SITE = ORIGIN + "/"
SUBJECTS = [TenantContext(account_id(ISSUER, label)) for label in ("a", "b")]
PREFERENCE = "synthetic-check-v1"


def require(condition):
    if not condition:
        raise RuntimeError("Preproduction check failed.")


class _FixedPage(PublicBrowserPool):
    """No page content or URLs from a caller. No outgoing browser HTTP requests."""
    def __init__(self):
        super().__init__(frozenset({ORIGIN}), human_demo_origin=ORIGIN)

    async def _guard_route(self, route):
        if route.request.url == SITE and route.request.resource_type == "document":
            await route.fulfill(status=200, content_type="text/html",
                                body="<title>Fixture</title><p>Preproduction fixture</p>")
        else:
            await route.abort("blockedbyclient")


async def _invoke(runtime, ctx, name, **args):
    marker = PRINCIPAL.set(ctx)
    try:
        return await runtime.invoke(name, args)
    finally:
        PRINCIPAL.reset(marker)


async def browsers(result, *, include_commercial_fixtures=False):
    """Two simultaneous synthetic users, with the same browser isolation as the sandbox."""
    a, b = SUBJECTS
    with TemporaryDirectory() as folder:
        gate = SandboxTenantGate(SandboxLedger(folder + "/fixture.sqlite", pro_price_mga=25000))
        async with fixture_mcp(gate, _FixedPage) as (runtime, open_pair, resume_with_grant):
            start = time.monotonic()
            result["chromium"] = "running"
            result["mcp_simulated_reconnect"] = "running"
            one, two = await open_pair(SITE)
            result["mcp_simulated_reconnect"] = "pass"
            result.update(chromium="pass", parallel_start_ms=int((time.monotonic() - start)*1000))
            result["isolation"] = "running"
            for actor, own, other in ((a, one, two), (b, two, one)):
                resumed = await _invoke(runtime, actor, "browser_session_status")
                require(resumed == {"status": "connected", "session_id": own})
                other_result = await _invoke(runtime, actor, "browser_snapshot", session_id=other)
                require("error" in other_result)
                page = await _invoke(runtime, actor, "browser_snapshot", session_id=own)
                require("Preproduction fixture" in page.get("text", ""))
            first = runtime._slots[a.account].pool
            second = runtime._slots[b.account].pool
            # Both clients must have worked without an entitlement. Each
            # account opened one browser and read one snapshot. Reconnect,
            # status and the rejected cross-account read must not add usage.
            result["free_access"] = "running"
            now = datetime.now(UTC)
            for actor in (a, b):
                usage = gate.ledger.usage(actor.account, now)
                require(usage["plan"] == "free" and usage["used"] == 2
                        and usage["remaining"] is not None)
            result["free_access"] = "pass"
            # Separate local-only fixtures. No URL or request may enable them.
            if include_commercial_fixtures:
                from account_qa import account_ui_check
                result["web_wallet_fixture"] = "running"
                await account_ui_check(first._browser, gate.ledger, a, b)
                result["web_wallet_fixture"] = "pass"
                result["mcp_grant_fixture"] = "running"
                await resume_with_grant(one)
                result["mcp_grant_fixture"] = "pass"
            lease = await runtime.begin_manual(a, one)
            require("error" in await _invoke(runtime, a, "browser_session_status"))
            await first.get(one).page.evaluate("v => localStorage.setItem('check',v)", PREFERENCE)
            require(await second.get(two).page.evaluate("localStorage.getItem('check')") is None)
            state = await first.capture_demo(one, ORIGIN)
            result["isolation"] = "pass"
            result["browser_queue"] = "running"
            third = TenantContext(account_id(ISSUER, "c"))
            queued = asyncio.create_task(_invoke(runtime, third, "browser_session_create", url=SITE))
            try:
                await asyncio.sleep(0)
                require(len(runtime._capacity_queue) == 1 and not queued.done())
                require((await runtime.end_manual(a, one, lease["lease_id"]))["closed"])
                three = (await queued)["session_id"]
                require(three not in (one, two) and not runtime._capacity_queue)
                page = runtime._slots[third.account].pool.get(three).page
                require(await page.evaluate("localStorage.getItem('check')") is None)
                require((await _invoke(runtime, b, "browser_session_status"))["session_id"] == two)
                result["browser_queue"] = "pass"
                result["lost_page_recovery"] = "running"
                # Disconnect only the synthetic third user's page. A status
                # probe must release its dead slot without creating a browser.
                await page.close()
                require(await _invoke(runtime, third, "browser_session_status") == {"status": "no_active_session"})
                require(third.account not in runtime._slots)
                require((await _invoke(runtime, b, "browser_session_status"))["session_id"] == two)
                result["lost_page_recovery"] = "pass"
            finally:
                queued.cancel()
                await asyncio.gather(queued, return_exceptions=True)
            require((await _invoke(runtime, b, "browser_session_close", session_id=two))["closed"])
            return state


def fixture_store(ledger, key, *, initialize):
    return SandboxProfileStore(ledger, keys={"qa-v1": key}, active_key="qa-v1",
                               consent=ProfileConsentRegistry(), test_origins=frozenset({ORIGIN}),
                               initialize=initialize)


def roundtrip(store, other, state, *, durable):
    """Only synthetic fixtures. Do not replace a previous or unreadable checkpoint."""
    a, b = SUBJECTS
    records = store.list_metadata(a)
    require(not other.list_metadata(b))
    if records:
        require(durable and len(records) == 1)
        pid = records[0]["profile_id"]
    else:
        sid = str(uuid4())
        approval = store.consent.issue_after_human_confirmation(a, "save", ORIGIN, sid)
        pid = store.save_approved(a, ORIGIN, state, session_id=sid, permit_id=approval,
                                  ttl_seconds=86400)["profile_id"]
    if durable:
        # Deliberately omit a WHERE clause to verify the database policy itself.
        with other.ledger._connection() as db:
            require(db.execute("SELECT count(*) FROM sandbox_encrypted_profiles").fetchone()[0] == 0)
    approval = other.consent.issue_after_human_confirmation(b, "restore", ORIGIN, pid)
    try:
        other.load_approved(b, pid, ORIGIN, permit_id=approval)
    except ValueError:
        pass
    else:
        raise RuntimeError("Other account could restore a profile.")
    approval = store.consent.issue_after_human_confirmation(a, "restore", ORIGIN, pid)
    recovered = store.load_approved(a, pid, ORIGIN, permit_id=approval)
    require(recovered == state)
    return pid, recovered, bool(records)


async def restore(state):
    pool = _FixedPage()
    try:
        session = await pool.restore_demo(ORIGIN, state)
        require(await session.page.evaluate("localStorage.getItem('check')") == PREFERENCE)
    finally:
        await pool.close_all()


def database(env):
    """Only return constant stage names. Never return connection or driver text."""
    try:
        opts = connection_options(env)
    except EndpointMismatch:
        return "endpoint"
    except IdentityMismatch:
        return "identity"
    except ValueError:
        return "format"
    stage = "connect"
    try:
        with psycopg.connect(**opts) as conn:
            stage = "transport"
            require(conn.pgconn.ssl_in_use)
            stage = "roles"
            check_connection(conn)
            stage = "visibility"
            require(conn.execute("SELECT count(*) FROM sandbox_encrypted_profiles").fetchone()[0] == 0)
    except psycopg.errors.ConnectionTimeout:
        return "timeout"
    except psycopg.errors.InvalidPassword:
        return "authentication"
    except Exception:  # noqa: BLE001 - host, diagnosis and exception details stay private
        return stage
    return "verified"


def durable_stores(env):
    material = env.get("NANOU_QA_PROFILE_KEY", "")
    require(32 <= len(material) <= 256 and len(set(material)) >= 12)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b"nanou-qa-profile-v1").derive(material.encode())
    return [fixture_store(ScopedProfileLedger(ctx, env), key, initialize=False) for ctx in SUBJECTS]


def revoke(store, pid):
    require(store.revoke(SUBJECTS[0], pid))
    require(not store.list_metadata(SUBJECTS[0]))


class _RollbackFixture(Exception):
    """Always discard the temporary account, including on success."""


def burst(env, store, state):
    """Exercise eight concurrent requests for eight independent synthetic accounts."""
    start = Barrier(8, timeout=10)
    data = _serialize_state(state, ORIGIN)

    def exercise(_):
        owner = account_id(ISSUER, str(uuid4()))
        ledger = ScopedProfileLedger(TenantContext(owner), env)
        pid = str(uuid4())
        expiry = int(time.time()) + 600
        first = store._seal(owner, pid, ORIGIN, expiry, data)
        second = store._seal(owner, pid, ORIGIN, expiry, data)
        start.wait()
        with suppress(_RollbackFixture), ledger._transaction() as db:
            ledger._ensure_account(db, owner)
            db.execute("""INSERT INTO sandbox_encrypted_profiles
                       (owner_id,profile_id,origin,expires_at,key_id,nonce,ciphertext)
                       VALUES (?,?,?,?,?,?,?)""", (owner, pid, ORIGIN, expiry, *first))
            require(db.execute("""UPDATE sandbox_encrypted_profiles
                                SET key_id=?,nonce=?,ciphertext=? WHERE profile_id=?""",
                               (*second, pid)).rowcount == 1)
            rows = db.execute("""SELECT origin,expires_at,key_id,nonce,ciphertext
                              FROM sandbox_encrypted_profiles""").fetchall()
            require(len(rows) == 1 and bytes(rows[0][3]) == second[1])
            require(store._open(owner, pid, rows[0]) == state)
            require(db.execute("DELETE FROM sandbox_encrypted_profiles WHERE profile_id=?",
                               (pid,)).rowcount == 1)
            raise _RollbackFixture
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        return sum(pool.map(exercise, range(8)))


async def checks(result, env):
    # Network credentials are removed before spawning Playwright/Chromium.
    configured = bool(env.get("NANOU_QA_DATABASE_URL"))
    if configured:
        result["tls_role"] = "running"
        stage = await asyncio.to_thread(database, env)
        result["tls_role"] = "pass" if stage == "verified" else "fail"
        result["database_check"] = stage
    state = await browsers(result)
    result["encrypted_roundtrip"] = "running"
    with TemporaryDirectory() as folder:
        ledger = SandboxLedger(folder + "/probe.sqlite", pro_price_mga=25000)
        store = fixture_store(ledger, os.urandom(32), initialize=True)
        pid, plain, _ = await asyncio.to_thread(roundtrip, store, store, state, durable=False)
        await restore(plain)
        await asyncio.to_thread(revoke, store, pid)
    result["encrypted_roundtrip"] = "pass"
    if result["tls_role"] != "pass" or not env.get("NANOU_QA_PROFILE_KEY"):
        return
    result["profile_batch"] = "running"
    a, b = await asyncio.to_thread(durable_stores, env)
    started = time.monotonic()
    completed = await asyncio.to_thread(burst, env, a, state)
    require(completed == 8)
    result.update(profile_batch="pass", profiles_completed=completed,
                  profile_batch_ms=int((time.monotonic() - started) * 1000))
    result["restart"] = "running"
    pid, restored, previous = await asyncio.to_thread(roundtrip, a, b, state, durable=True)
    if previous:
        await restore(restored)
        await asyncio.to_thread(revoke, a, pid)
        result["restart"] = "restored_and_revoked"
    else:
        result["restart"] = "checkpoint_saved"


async def run_once(result, env):
    try:
        await asyncio.wait_for(checks(result, env), timeout=145)
    except Exception:  # noqa: BLE001 - never expose driver or browser diagnostics
        for name in tuple(result):
            if result[name] == "running":
                result[name] = "fail"
        result["check"] = "failed"
    else:
        result["check"] = "finished"
    finally:
        env.clear()


@asynccontextmanager
async def lifespan(app):
    if (os.geteuid() == 0 or os.environ.get("NANOU_QA_PROBE_ONLY") != "true" or
            any(k.startswith(("NANOU_PRIVATE_", "NANOU_OAUTH_", "NANOU_PUBLIC_", "NANOU_AGENT_",
                              "NANOU_PAPI_", "NANOU_BROWSER_", "NANOU_CREDENTIAL_")) for k in os.environ)):
        raise RuntimeError("Dedicated non-root QA worker required.")
    env = {name: os.environ.pop(name, "") for name in
           ("NANOU_QA_DATABASE_URL", "NANOU_QA_PROFILE_KEY", "NANOU_QA_DB_HOST")}
    app.state.result = {"check": "running", "tls_role": "blocked", "profile_batch": "blocked",
                            "chromium": "pending",
                            "isolation": "pending", "encrypted_roundtrip": "pending", "restart": "blocked"}
    task = asyncio.create_task(run_once(app.state.result, env))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def health(request):
    # A read cannot trigger or repeat a probe. No inputs, data or exceptions exposed.
    return JSONResponse({"status": "ok", "qa": request.app.state.result},
                        headers={"Cache-Control": "no-store"})


app = Starlette(routes=[Route("/healthz", health, methods=["GET"])], lifespan=lifespan)
