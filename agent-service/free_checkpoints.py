"""Opt-in QA checkpoints. Restore only a trusted GET, never replay an action."""
import asyncio
from contextvars import ContextVar
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from mcp.types import ToolAnnotations
from public_runtime import PRINCIPAL
from tenant_policy import TenantContext

_restore = ContextVar("free_rc_restore", default=None)


class Checkpoints:
    def __init__(self, ledger, key, pages):
        self.ledger = ledger
        self.cipher = AESGCM(key)
        self.pages = pages

    def encode(self, owner, state):
        if state["url"] not in self.pages:
            raise ValueError("Unapproved page")
        data = json.dumps(state, separators=(",", ":")).encode()
        if len(data) > 65508:
            raise ValueError("Oversize profile")
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, data, ("free-rc-v1:" + owner).encode())

    def decode(self, owner, blob):
        state = json.loads(self.cipher.decrypt(blob[:12], blob[12:], ("free-rc-v1:" + owner).encode()))
        if state["url"] not in self.pages:
            raise ValueError("Unapproved page")
        return state

    def save(self, owner, state):
        blob = self.encode(owner, state)
        with self.ledger._transaction() as db:
            db.execute("""INSERT INTO free_profiles(owner,sealed,expires_at)
                VALUES(?,?,now()+interval '24 hours')
                ON CONFLICT(owner) DO UPDATE SET sealed=excluded.sealed,expires_at=excluded.expires_at""",
                       (owner, blob))

    def load(self, owner):
        with self.ledger._connection() as db:
            row = db.execute("SELECT sealed FROM free_profiles WHERE owner=? AND expires_at>now()",
                             (owner,)).fetchone()
        return self.decode(owner, bytes(row[0])) if row else None

    def delete(self, owner):
        with self.ledger._transaction() as db:
            db.execute("DELETE FROM free_profiles WHERE owner=?", (owner,))

    def purge(self):
        with self.ledger._transaction() as db:
            db.execute("DELETE FROM free_profiles WHERE expires_at<=now()")


async def perform(runtime, store, operation, session_id=""):
    ctx = PRINCIPAL.get()
    if not isinstance(ctx, TenantContext):
        return {"error": "Authentication required."}
    try:
        async with runtime._turn(ctx.account):
            if operation == "forget":
                await asyncio.to_thread(store.delete, ctx.account)
                return {"forgotten": True}
            if operation == "restore":
                if ctx.account in runtime._slots:
                    return {"error": "Close the current browser first."}
                state = await asyncio.to_thread(store.load, ctx.account)
                if state is None:
                    return {"error": "No saved profile."}
                reset = _restore.set((ctx.account, state))
                try:
                    return await runtime._dispatch(ctx, "browser_session_create", {"url": state["url"]})
                finally:
                    _restore.reset(reset)
            slot = runtime._slots.get(ctx.account)
            if (operation != "save" or not slot or slot.session_id != session_id
                    or slot.manual or slot.quarantined):
                return {"error": "Session unavailable."}
            await asyncio.to_thread(runtime.gate.require, ctx, "session", session_id)
            session = slot.pool.get(session_id)
            async with session.lock:
                storage = await asyncio.wait_for(session.context.storage_state(), 6)
                state = {"url": session.page.url, "storage": storage}
            await asyncio.to_thread(store.save, ctx.account, state)
            return {"saved": True, "expires_in_hours": 24}
    except Exception:
        return {"error": "Profile action unavailable."}


def register(mcp, runtime, store):
    change = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)

    @mcp.tool(annotations=change)
    async def browser_profile_save(session_id: str) -> dict:
        """Only on explicit request, replace your encrypted QA page and site state for 24 hours."""
        return await perform(runtime, store, "save", session_id)

    @mcp.tool(annotations=change)
    async def browser_profile_forget() -> dict:
        """Delete your saved QA checkpoint on explicit request. Current session stays open."""
        return await perform(runtime, store, "forget")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    async def browser_profile_restore() -> dict:
        """Reopen your saved QA page in an empty browser slot. Uses one session creation."""
        return await perform(runtime, store, "restore")
