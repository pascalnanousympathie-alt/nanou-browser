"""Operator-only startup test. No HTTP trigger or caller-controlled destination."""
import asyncio
import hashlib
import time
from contextlib import asynccontextmanager

from starlette.responses import JSONResponse

from free_checkpoints import PRINCIPAL, TenantContext, perform


def install(inner, runtime, store, pages):
    previous = inner.router.lifespan_context
    result = {"mode": "restricted", "transport": "verify-full", "test": "starting"}

    async def smoke():
        started = time.monotonic()
        handles = []
        step = "prepare"

        async def invoke(owner, name, **args):
            reset = PRINCIPAL.set(owner)
            try:
                if name in ("save", "restore", "forget"):
                    return await perform(runtime, store, name, **args)
                return await runtime.invoke(name, args)
            finally:
                PRINCIPAL.reset(reset)

        async def open_one(ctx, url):
            result = await invoke(ctx, "browser_session_create", url=url)
            sid = result["session_id"]
            handles.append((ctx, sid))
            snapshot = await invoke(ctx, "browser_snapshot", session_id=sid)
            if snapshot.get("url") != url or snapshot.get("title") != "Example Domain":
                raise ValueError()
            return sid

        first, second = [TenantContext(hashlib.sha256(("fixed-rc-check-" + x).encode()).hexdigest())
                         for x in ("one", "two")]
        a, b = sorted(pages)
        try:
            previous_state = await asyncio.to_thread(store.load, first.account)
            if previous_state is not None:
                step = "restart-restore"
                reopened = await invoke(first, "restore")
                fresh = reopened["session_id"]
                handles.append((first, fresh))
                page = runtime._slots[first.account].pool.get(fresh).page
                if reopened["url"] != a or not await page.evaluate(
                        "() => localStorage.getItem('nanou-qa-check') === 'restart-v1'"):
                    raise ValueError()
                if not (await invoke(first, "browser_session_close", session_id=fresh)).get("closed"):
                    raise ValueError()
                handles.remove((first, fresh))
                result["restart"] = "restored"
            step = "concurrent-navigation"
            opened = await asyncio.gather(open_one(first, a), open_one(second, b), return_exceptions=True)
            if any(isinstance(s, BaseException) for s in opened):
                raise ValueError()
            one, two = opened
            step = "isolation"
            for ctx, wrong in ((first, two), (second, one)):
                denied = await invoke(ctx, "browser_snapshot", session_id=wrong)
                if denied.get("error") != "Resource unavailable.":
                    raise ValueError()
            step = "checkpoint"
            test_page = runtime._slots[first.account].pool.get(one).page
            await test_page.evaluate("() => localStorage.setItem('nanou-qa-check','restart-v1')")
            if not (await invoke(first, "save", session_id=one)).get("saved"):
                raise ValueError()
            if await asyncio.to_thread(store.load, second.account) is not None:
                raise ValueError()
            step = "close"
            for ctx, sid in list(handles):
                if not (await invoke(ctx, "browser_session_close", session_id=sid)).get("closed"):
                    raise ValueError()
                handles.remove((ctx, sid))
            step = "restore"
            restored = await invoke(first, "restore")
            sid = restored["session_id"]
            handles.append((first, sid))
            if restored["url"] != a or sid == one:
                raise ValueError()
            page = runtime._slots[first.account].pool.get(sid).page
            if not await page.evaluate("() => localStorage.getItem('nanou-qa-check') === 'restart-v1'"):
                raise ValueError()
            step = "forget"
            if not (await invoke(first, "forget")).get("forgotten"):
                raise ValueError()
            if await asyncio.to_thread(store.load, first.account) is not None:
                raise ValueError()
            if previous_state is None:
                step = "restart-fixture"
                if not (await invoke(first, "save", session_id=sid)).get("saved"):
                    raise ValueError()
                result["restart"] = "seeded"
            result["test"] = "passed"
        except Exception:
            result.update(test="failed", stage=step)
        finally:
            for ctx, sid in handles:
                if not (await invoke(ctx, "browser_session_close", session_id=sid)).get("closed"):
                    result.update(test="failed", stage="cleanup")
            result["elapsed_ms"] = round((time.monotonic() - started) * 1000)

    async def cleanup():
        while True:
            await asyncio.sleep(900)
            await asyncio.to_thread(store.purge)

    @asynccontextmanager
    async def lifespan(app):
        async with previous(app):
            tasks = [asyncio.create_task(smoke()), asyncio.create_task(cleanup())]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    inner.router.lifespan_context = lifespan
    return result


def guarded(app, result):
    async def dispatch(scope, receive, send):
        if scope["type"] == "http":
            if scope["path"] == "/healthz":
                return await JSONResponse(result, headers={"Cache-Control": "no-store"})(scope, receive, send)
            if scope["path"] == "/mcp" and result["test"] != "passed":
                return await JSONResponse({"error": "QA not ready"}, status_code=503)(scope, receive, send)
        await app(scope, receive, send)
    return dispatch
