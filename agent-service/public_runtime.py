"""Bounded, separate public-sandbox dispatch; no owner server routes mounted.

One live browser pool per verified account. Only calls for the same account
are serialized. The database is the
durable metering/ownership ledger, not a store for browser cookies.
"""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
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
MANUAL_IDLE_SECONDS = 180
CAPACITY_WAIT_SECONDS = 8


@dataclass
class _Slot:
    pool: Any
    session_id: str | None = None
    last_used: float = 0
    quarantined: bool = False
    manual: ManualLease | None = None


@dataclass
class _Turn:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0


class PublicSandboxRuntime:
    def __init__(self, gate: SandboxTenantGate, pool_factory: Callable[[], Any],
                 *, max_accounts: int = 2, idle_seconds: int = 1800):
        if type(max_accounts) is not int or max_accounts < 1:
            raise ValueError("A positive browser pool budget is required.")
        if type(idle_seconds) is not int or idle_seconds < 60:
            raise ValueError("Sandbox idle timeout must be at least 60 seconds.")
        self.gate = gate
        self.pool_factory = pool_factory
        self.max_accounts = max_accounts
        self.idle_seconds = idle_seconds
        self._slots: dict[str, _Slot] = {}
        self._turns: dict[str, _Turn] = {}
        self._creating: set[str] = set()
        self._capacity_queue: deque[asyncio.Event] = deque()
        self._drained = asyncio.Event()
        self._drained.set()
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
        self._notify_capacity()
        ledger_ok = True
        if slot.session_id:
            try:
                await asyncio.to_thread(self.gate.release, TenantContext(owner), "session", slot.session_id)
            except Exception:
                # Stale durable ownership alone never authorizes a session;
                # the live pool mapping is also required on every call.
                ledger_ok = False
        return True, ledger_ok

    def _expired(self, slot):
        if slot.manual is not None and not slot.quarantined:
            return slot.manual.expired()
        # The owner turn serializes teardown. Do not evict a live page for
        # an HTTP error, interrupted transport, or uncertain prior cleanup.
        if not slot.quarantined and slot.session_id:
            lost = getattr(slot.pool, "session_lost", None)
            if lost is not None and lost(slot.session_id) is True:
                return True
        return time.monotonic() - slot.last_used >= self.idle_seconds

    @asynccontextmanager
    async def _turn(self, owner: str):
        # All registry changes happen on one event loop, without suspension.
        # Count waiters too so cancellation cannot create two locks for one user.
        if self._stopping:
            raise AccessDenied("Sandbox is shutting down.")
        turn = self._turns.setdefault(owner, _Turn())
        if turn.users >= 9:
            raise AccessDenied("Your browser queue is full. Retry later.")
        turn.users += 1
        self._drained.clear()
        try:
            try:
                async with asyncio.timeout(15):
                    await turn.lock.acquire()
            except TimeoutError:
                raise AccessDenied("Your previous action is still running. Retry later.") from None
            try:
                if self._stopping:
                    raise AccessDenied("Sandbox is shutting down.")
                slot = self._slots.get(owner)
                if slot and self._expired(slot):
                    with CancelScope(shield=True):
                        await self._destroy(owner, slot)
                yield
            finally:
                turn.lock.release()
        finally:
            turn.users -= 1
            if not turn.users:
                del self._turns[owner]
            if not self._turns:
                self._drained.set()

    async def _expire(self, *, need_space=False):
        for owner, slot in list(self._slots.items()):
            if self._stopping or (need_space and not self._full()):
                break
            if (owner not in self._turns and self._slots.get(owner) is slot
                    and self._expired(slot)):
                # Never wait for an in-flight browser or destroy a replaced slot.
                async with self._turn(owner):
                    pass

    def _full(self):
        return len(self._slots) + len(self._creating) >= self.max_accounts

    def _notify_capacity(self):
        if self._capacity_queue and not self._full():
            self._capacity_queue[0].set()

    async def _wait_for_capacity(self):
        # One waiter per owner because the owner turn is already held.
        # Bound memory even when callers outnumber the available browsers.
        if len(self._capacity_queue) >= 4 * self.max_accounts:
            raise AccessDenied("Sandbox capacity reached. Retry later.")
        event = asyncio.Event()
        self._capacity_queue.append(event)
        self._notify_capacity()
        try:
            async with asyncio.timeout(CAPACITY_WAIT_SECONDS):
                await event.wait()
            if self._stopping:
                raise AccessDenied("Sandbox is shutting down.")
        except TimeoutError:
            raise AccessDenied("Sandbox capacity reached. Retry later.") from None
        finally:
            self._capacity_queue.remove(event)
            if event.is_set() and not self._stopping:
                # Cancellation after notification must not strand the next
                # waiter. Let the current caller reserve first, without an await.
                asyncio.get_running_loop().call_soon(self._notify_capacity)

    @asynccontextmanager
    async def _reserve(self, owner):
        if self._full():
            await self._expire(need_space=True)
        if not self._stopping and (self._full() or self._capacity_queue):
            await self._wait_for_capacity()
        if self._stopping or self._full():
            raise AccessDenied("Sandbox capacity reached. Retry later.")
        # Reserve before the first ledger await. A rejected or cancelled
        # authorization must release capacity without creating a browser.
        self._creating.add(owner)
        try:
            yield
        finally:
            self._creating.remove(owner)
            self._notify_capacity()

    async def invoke(self, name: str, arguments: dict) -> Any:
        ctx = PRINCIPAL.get()
        if not isinstance(ctx, TenantContext):
            return {"error": "Authentication required."}
        if name not in PUBLIC_TOOLS:
            return {"error": "Tool unavailable in this sandbox."}
        if not isinstance(arguments, dict) or any(k in arguments for k in ("owner", "account", "account_id", "tenant_id")):
            return {"error": "Invalid tool arguments."}
        try:
            async with self._turn(ctx.account):
                return await self._dispatch(ctx, name, arguments)
        except AccessDenied as exc:
            return {"error": str(exc)}
        except Exception:
            # Never echo database DSNs, OAuth tokens, browser errors or stack traces.
            return {"error": "Sandbox operation failed."}

    async def _dispatch(self, ctx, name, arguments):
        owner = ctx.account
        slot = self._slots.get(owner)
        if name == "browser_session_create":
            if slot is not None:
                return {"error": "Close your existing session before creating another."}
            url = arguments.get("url")
            if not isinstance(url, str) or not url or len(url) > 2048:
                return {"error": "Invalid browser URL."}
            async with self._reserve(owner):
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
        resume = name == "browser_session_status" and arguments.get("session_id", "") == ""
        if resume:
            if slot is None:
                return {"status": "no_active_session"}
            if slot.manual is not None or slot.quarantined or not slot.session_id:
                raise AccessDenied("Resource unavailable.")
            arguments = {"session_id": slot.session_id}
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
        if resume:
            if (not isinstance(result, dict) or result.get("session_id") != session_id
                    or result.get("closed", False) is not False):
                raise AccessDenied("Resource unavailable.")
            # A reconnect needs only the validated handle, never page content.
            result = {"status": "connected", "session_id": session_id}
        slot.last_used = time.monotonic()
        if name == "browser_screenshot":
            if (not isinstance(result, bytes) or not result.startswith(b"\x89PNG\r\n\x1a\n")
                    or len(result) > MAX_SCREENSHOT_BYTES):
                return {"error": "Screenshot unavailable or exceeds sandbox limit."}
        return result

    @staticmethod
    def _manual_grant(ctx, session_id, ttl_seconds, login_deadline):
        lease = ManualLease.create(ctx.account, session_id, ttl_seconds)
        if login_deadline is None:
            return lease
        deadline = min(lease.expires_monotonic, login_deadline(active=True))
        if deadline <= time.monotonic():
            raise AccessDenied("Independent human login required.")
        return replace(lease, expires_monotonic=deadline)

    async def begin_manual(self, ctx: TenantContext, session_id: str, *, ttl_seconds: int = MANUAL_IDLE_SECONDS,
                           login_deadline=None):
        """Server-internal. Caller MUST independently verify human consent.

        Not mounted as an MCP/REST endpoint. Uses the same account lock as dispatch
        so a lease cannot begin while a model operation is still running.
        """
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise AccessDenied("Separate human approval required.")
        session_id = _resource(session_id)
        async with self._turn(ctx.account):
            slot = self._slots.get(ctx.account)
            if slot is None or slot.quarantined or slot.manual is not None or slot.session_id != session_id:
                raise AccessDenied("Resource unavailable.")
            await asyncio.to_thread(self.gate.require, ctx, "session", session_id)
            slot.manual = self._manual_grant(ctx, session_id, ttl_seconds, login_deadline)
            slot.last_used = time.monotonic()
            return {"lease_id": slot.manual.lease_id, "session_id": session_id,
                    "expires_in_seconds": (ttl_seconds if login_deadline is None
                                           else max(0, int(slot.manual.expires_monotonic - slot.last_used)))}

    async def end_manual(self, ctx: TenantContext, session_id: str, lease_id: str):
        """Server-internal. Destroy the context instead of returning it to AI.

        Until a separately reviewed resume policy and UI exist, manual input
        may contain secrets and must never be exposed after release.
        """
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise AccessDenied("Separate human approval required.")
        session_id, lease_id = _resource(session_id), _resource(lease_id)
        async with self._turn(ctx.account):
            slot = self._slots.get(ctx.account)
            if (slot is None or slot.session_id != session_id or slot.manual is None
                    or slot.manual.lease_id != lease_id):
                raise AccessDenied("Resource unavailable.")
            with CancelScope(shield=True):
                closed, ledger_ok = await self._destroy(ctx.account, slot)
            return {"closed": closed, "ownership_cleanup_pending": not ledger_ok}

    @staticmethod
    def _require_human(ctx):
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise AccessDenied("Separate human approval required.")

    async def _human_slot(self, ctx, session_id, lease_id):
        # Must be called with the same account lock as model dispatch.
        self._require_human(ctx)
        slot = self._slots.get(ctx.account)
        if (slot is None or slot.quarantined or slot.session_id != _resource(session_id)
                or slot.manual is None or slot.manual.lease_id != _resource(lease_id)
                or slot.manual.expired()):
            raise AccessDenied("Manual session unavailable.")
        await asyncio.to_thread(self.gate.require, ctx, "session", session_id)
        if slot.manual.expired():
            raise AccessDenied("Manual session expired.")
        return slot

    async def human_status(self, ctx):
        self._require_human(ctx)
        async with self._turn(ctx.account):
            slot = self._slots.get(ctx.account)
            if slot is None:
                return {}
            return {"session_id": slot.session_id, "quarantined": slot.quarantined,
                    "lease_id": slot.manual.lease_id if slot.manual else None,
                    "manual_until": slot.manual.expires_monotonic if slot.manual else None}

    async def human_frame(self, ctx, session_id, lease_id):
        self._require_human(ctx)
        async with self._turn(ctx.account):
            slot = await self._human_slot(ctx, session_id, lease_id)
            frame = await asyncio.wait_for(slot.pool.demo_frame(session_id), timeout=10)
            if (slot.manual.expired() or not isinstance(frame, bytes)
                    or not frame.startswith(bytes.fromhex("89504e470d0a1a0a"))
                    or len(frame) > MAX_SCREENSHOT_BYTES):
                raise AccessDenied("Frame unavailable.")
            return frame

    @staticmethod
    def _continue(slot, login_deadline):
        # The trusted human console supplies the deadline. Neither the HTTP
        # form nor MCP can choose a duration or renew a terminated lease.
        if slot.manual.expired():
            raise AccessDenied("Manual session expired.")
        deadline = min(time.monotonic() + MANUAL_IDLE_SECONDS, login_deadline(active=True))
        if deadline <= time.monotonic() or slot.manual.expired():
            raise AccessDenied("Manual session expired.")
        slot.manual = replace(slot.manual, expires_monotonic=deadline)

    async def continue_manual(self, ctx, session_id, lease_id, login_deadline):
        self._require_human(ctx)
        async with self._turn(ctx.account):
            slot = await self._human_slot(ctx, session_id, lease_id)
            self._continue(slot, login_deadline)

    async def human_input(self, ctx, session_id, lease_id, action, value, *, login_deadline=None):
        self._require_human(ctx)
        if action == "click":
            valid = (isinstance(value, tuple) and len(value) == 2
                     and all(type(x) is int for x in value)
                     and 0 <= value[0] < 1280 and 0 <= value[1] < 800)
        elif action == "text":
            valid = (isinstance(value, str) and 1 <= len(value) <= 256
                     and all(c.isprintable() for c in value))
        elif action == "key":
            valid = value in ("Tab", "Shift+Tab", "Enter", "Escape", "Backspace", "ArrowDown", "ArrowUp")
        else:
            valid = False
        if not valid:
            raise ValueError("Invalid bounded demo input.")
        async with self._turn(ctx.account):
            slot = await self._human_slot(ctx, session_id, lease_id)
            # Human demo actions are bounded by the lease and serialized.
            # No model-visible input value or returned page content.
            if login_deadline is not None:
                login_deadline()
            await asyncio.wait_for(slot.pool.demo_input(session_id, action, value), timeout=8)
            if slot.manual.expired():
                raise AccessDenied("Manual session expired.")
            if login_deadline is not None:
                self._continue(slot, login_deadline)

    def _check_profile_store(self, store):
        from public_profile_store import SandboxProfileStore
        if not isinstance(store, SandboxProfileStore) or store.ledger is not self.gate.ledger:
            raise ValueError("Dedicated runtime profile store required.")

    async def human_save(self, ctx, session_id, lease_id, origin, store):
        self._require_human(ctx)
        self._check_profile_store(store)
        async with self._turn(ctx.account):
            slot = await self._human_slot(ctx, session_id, lease_id)
            # This internal entry is called only after the separately
            # authenticated human confirms exact origin and purpose in the UI.
            permit = store.consent.issue_after_human_confirmation(ctx, "save", origin, session_id)
            state = await asyncio.wait_for(slot.pool.capture_demo(session_id, origin), timeout=8)
            if slot.manual.expired():
                raise AccessDenied("Manual session expired.")
            return await asyncio.to_thread(store.save_approved, ctx, origin, state,
                                           session_id=session_id, permit_id=permit)

    async def human_restore(self, ctx, profile_id, origin, store, *, login_deadline=None):
        self._require_human(ctx)
        self._check_profile_store(store)
        profile_id = _resource(profile_id)
        async with self._turn(ctx.account):
            if ctx.account in self._slots:
                raise AccessDenied("Close your existing session before restoring.")
            async with self._reserve(ctx.account):
                if login_deadline is not None:
                    login_deadline()
                permit = store.consent.issue_after_human_confirmation(ctx, "restore", origin, profile_id)
                state = await asyncio.to_thread(store.load_approved, ctx, profile_id, origin, permit_id=permit)
                await asyncio.to_thread(self.gate.authorize, ctx, "browser_session_create",
                                        {"url": origin + "/"}, datetime.now(timezone.utc))
                slot = _Slot(self.pool_factory(), last_used=time.monotonic())
                self._slots[ctx.account] = slot
            try:
                session = await asyncio.wait_for(slot.pool.restore_demo(origin, state), timeout=40)
                slot.session_id = _resource(session.session_id)
                await asyncio.to_thread(self.gate.bind_created, ctx, "session", slot.session_id)
                slot.manual = self._manual_grant(ctx, slot.session_id, MANUAL_IDLE_SECONDS, login_deadline)
                slot.last_used = time.monotonic()
                return {"session_id": slot.session_id, "lease_id": slot.manual.lease_id}
            except BaseException:
                slot.quarantined = True
                with CancelScope(shield=True):
                    await self._destroy(ctx.account, slot)
                raise

    async def maintain(self):
        while not self._stopping:
            await asyncio.sleep(30)
            await self._expire()

    async def shutdown(self):
        self._stopping = True
        for event in self._capacity_queue:
            event.set()
        await self._drained.wait()
        for owner, slot in list(self._slots.items()):
            await self._destroy(owner, slot)
