"""Bounded, separate public-sandbox dispatch; no owner server routes mounted.

One live browser pool per verified account; one session per pool, globally
serialized calls in this initial development runtime. The database is the
durable metering/ownership ledger, not a store for browser cookies.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Any, Callable

from anyio import CancelScope

from tenant_policy import AccessDenied, SandboxTenantGate, TenantContext, _resource
from manual_control import ManualLease

PRINCIPAL: ContextVar[TenantContext | None] = ContextVar("nanou_public_principal", default=None)

# Only this explicit read/navigation subset is exposed. Owner credentials,
# browser writes, autonomous tasks, profiles, files and admin routes remain off.
OPERATIONS = {
    "browser_session_status": "status",
    "browser_navigate": "navigate",
    "browser_snapshot": "snapshot",
    "browser_form_controls": "form_controls",
    "browser_scroll": "scroll",
    "browser_screenshot": "screenshot",
}
PUBLIC_TOOLS = frozenset(OPERATIONS) | {"browser_session_create", "browser_session_close"}
MAX_SCREENSHOT_BYTES = 3 * 1024 * 1024


@dataclass
class _Slot:
    pool: Any
    session_id: str | None = None
    last_used: float = 0
    quarantined: bool = False
    manual: ManualLease | None = None


class PublicSandboxRuntime:
    def __init__(self, gate: SandboxTenantGate, pool_factory: Callable[[], Any],
                 *, max_accounts: int = 2, idle_seconds: int = 900):
        if type(max_accounts) is not int or not 1 <= max_accounts <= 4:
            raise ValueError("Sandbox supports 1-4 active account pools.")
        if type(idle_seconds) is not int or not 60 <= idle_seconds <= 1800:
            raise ValueError("Sandbox idle timeout must be 60-1800 seconds.")
        self.gate = gate
        self.pool_factory = pool_factory
        self.max_accounts = max_accounts
        self.idle_seconds = idle_seconds
        self._slots: dict[str, _Slot] = {}
        self._lock = asyncio.Lock()
        self._stopping = False

    async def _destroy(self, owner: str, slot: _Slot) -> tuple[bool, bool]:
        # Mark unavailable before any await. If cleanup is uncertain, retain
        # the quarantined slot so it cannot be reused or free capacity.
        slot.quarantined = True
        slot.last_used = time.monotonic()
        try:
            await asyncio.wait_for(slot.pool.close_all(), timeout=12)
        except Exception:
            return False, False
        self._slots.pop(owner, None)
        ledger_ok = True
        if slot.session_id:
            try:
                await asyncio.to_thread(self.gate.release, TenantContext(owner), "session", slot.session_id)
            except Exception:
                # Stale durable ownership alone never authorizes a session;
                # the live pool mapping is also required on every call.
                ledger_ok = False
        return True, ledger_ok

    async def _expire(self):
        now = time.monotonic()
        for owner, slot in list(self._slots.items()):
            # Quarantined cleanup retries are bounded by idle_seconds.
            # A live manual lease has its own expiry, not the model idle timer.
            if slot.manual is not None and not slot.quarantined:
                expired = slot.manual.expired()
            else:
                expired = now - slot.last_used >= self.idle_seconds
            if expired:
                await self._destroy(owner, slot)

    async def invoke(self, name: str, arguments: dict) -> Any:
        ctx = PRINCIPAL.get()
        if not isinstance(ctx, TenantContext):
            return {"error": "Authentication required."}
        if name not in PUBLIC_TOOLS:
            return {"error": "Tool unavailable in this sandbox."}
        if not isinstance(arguments, dict) or any(k in arguments for k in ("owner", "account", "account_id", "tenant_id")):
            return {"error": "Invalid tool arguments."}
        if self._stopping or self._lock.locked():
            return {"error": "Sandbox busy. Retry later."}

        # No unbounded operation queue, no pool eviction across tenants.
        async with self._lock:
            await self._expire()
            owner = ctx.account
            slot = self._slots.get(owner)
            try:
                if name == "browser_session_create":
                    if slot is not None:
                        return {"error": "Close your existing session before creating another."}
                    if len(self._slots) >= self.max_accounts:
                        return {"error": "Sandbox capacity reached."}
                    url = arguments.get("url")
                    if not isinstance(url, str) or not url or len(url) > 2048:
                        return {"error": "Invalid browser URL."}
                    await asyncio.to_thread(self.gate.authorize, ctx, name, arguments, datetime.now(timezone.utc))
                    slot = _Slot(self.pool_factory(), last_used=time.monotonic())
                    self._slots[owner] = slot
                    try:
                        session = await asyncio.wait_for(slot.pool.create(url), timeout=40)
                        slot.session_id = _resource(session.session_id)
                        await asyncio.to_thread(self.gate.bind_created, ctx, "session", slot.session_id)
                        status = await slot.pool.status(slot.session_id)
                        slot.last_used = time.monotonic()
                        return {"session_id": slot.session_id, "url": status["url"], "sandbox": True}
                    except BaseException:
                        # Keep this slot unavailable on cancellation; the ASGI
                        # request's cancellation scope must not interrupt teardown.
                        slot.quarantined = True
                        with CancelScope(shield=True):
                            await self._destroy(owner, slot)
                        raise

                # Check the live owner slot AND the durable authorization before
                # calling a browser method. Caller-provided IDs never select a pool.
                session_id = _resource(arguments.get("session_id"))
                if slot is None or slot.session_id != session_id:
                    raise AccessDenied("Resource unavailable.")
                if slot.manual is not None:
                    # No model-visible status, screenshot, form contents, page
                    # mutation or close while a human lease owns this context.
                    raise AccessDenied("Session is reserved for manual control.")
                if name == "browser_session_close":
                    # Local owner may retry cleanup of a quarantined pool even
                    # when the durable ownership ledger is unavailable.
                    with CancelScope(shield=True):
                        closed, ledger_ok = await self._destroy(owner, slot)
                    return {"session_id": session_id, "closed": closed,
                            "ownership_cleanup_pending": not ledger_ok}
                if slot.quarantined:
                    raise AccessDenied("Resource unavailable.")
                await asyncio.to_thread(self.gate.authorize, ctx, name, arguments, datetime.now(timezone.utc))
                params = {k: v for k, v in arguments.items() if k != "session_id"}
                result = await asyncio.wait_for(
                    getattr(slot.pool, OPERATIONS[name])(session_id, **params), timeout=30
                )
                slot.last_used = time.monotonic()
                if name == "browser_screenshot":
                    if (not isinstance(result, bytes) or not result.startswith(b"\x89PNG\r\n\x1a\n")
                            or len(result) > MAX_SCREENSHOT_BYTES):
                        return {"error": "Screenshot unavailable or exceeds sandbox limit."}
                return result
            except AccessDenied as exc:
                return {"error": str(exc)}
            except Exception:
                # Never echo database DSNs, OAuth tokens, browser errors or stack traces.
                return {"error": "Sandbox operation failed."}

    async def begin_manual(self, ctx: TenantContext, session_id: str, *, ttl_seconds: int = 180):
        """Server-internal. Caller MUST independently verify human consent.

        Not mounted as an MCP/REST endpoint. Uses the same lock as dispatch
        so a lease cannot begin while a model operation is still running.
        """
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise AccessDenied("Separate human approval required.")
        session_id = _resource(session_id)
        if self._stopping or self._lock.locked():
            raise AccessDenied("Sandbox busy. Retry later.")
        async with self._lock:
            await self._expire()
            slot = self._slots.get(ctx.account)
            if slot is None or slot.quarantined or slot.manual is not None or slot.session_id != session_id:
                raise AccessDenied("Resource unavailable.")
            await asyncio.to_thread(self.gate.require, ctx, "session", session_id)
            slot.manual = ManualLease.create(ctx.account, session_id, ttl_seconds)
            slot.last_used = time.monotonic()
            return {"lease_id": slot.manual.lease_id, "session_id": session_id,
                    "expires_in_seconds": ttl_seconds}

    async def end_manual(self, ctx: TenantContext, session_id: str, lease_id: str):
        """Server-internal. Destroy the context instead of returning it to AI.

        Until a separately reviewed resume policy and UI exist, manual input
        may contain secrets and must never be exposed after release.
        """
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise AccessDenied("Separate human approval required.")
        session_id, lease_id = _resource(session_id), _resource(lease_id)
        async with self._lock:
            slot = self._slots.get(ctx.account)
            if (slot is None or slot.session_id != session_id or slot.manual is None
                    or slot.manual.lease_id != lease_id):
                raise AccessDenied("Resource unavailable.")
            with CancelScope(shield=True):
                closed, ledger_ok = await self._destroy(ctx.account, slot)
            return {"closed": closed, "ownership_cleanup_pending": not ledger_ok}

    async def maintain(self):
        while not self._stopping:
            await asyncio.sleep(30)
            if not self._lock.locked():
                async with self._lock:
                    with CancelScope(shield=True):
                        await self._expire()

    async def shutdown(self):
        self._stopping = True
        async with self._lock:
            for owner, slot in list(self._slots.items()):
                await self._destroy(owner, slot)
