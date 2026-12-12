"""Public-edition tenant policy prototype. No existing MCP route imports this.

The caller must obtain the account from verified OAuth, not from tool arguments.
This gate alone is not a substitute for binding ownership inside BrowserPool,
RunRegistry, storage and every REST/resource/UI path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from commercial_store import SandboxLedger, _account

# All current tools are explicitly classified. Unknown tools fail closed.
SESSION_REQUIRED = frozenset({
    "browser_session_status", "browser_navigate", "browser_snapshot",
    "browser_click", "browser_fill", "browser_press", "browser_wait",
    "browser_back", "browser_form_controls", "browser_select", "browser_check",
    "browser_scroll", "browser_screenshot", "browser_session_close",
    "browser_tabs_list", "browser_tab_create", "browser_tab_switch", "browser_tab_close",
    "browser_reload", "browser_find_text", "browser_resize_viewport",
})
RUN_REQUIRED = frozenset({"browser_task_status", "browser_task_cancel"})
SESSION_OPTIONAL = frozenset({"browser_open_ui", "browser_start_task"})
NO_RESOURCE = frozenset({
    "browser_search", "browser_fetch", "browser_fetch_many",
    "browser_session_create", "browser_run_task",
})
# Server-wide env credentials belong to the existing owner preview only.
OWNER_ONLY = frozenset({"browser_credential_status", "browser_fill_saved_login"})
FREE_HOUSEKEEPING = frozenset({
    "browser_open_ui", "browser_session_status", "browser_task_status",
    "browser_session_close", "browser_task_cancel", "browser_tabs_list", "browser_tab_close",
})
# Autonomous execution and multi-fetch need separate cost/rate budgets before
# deployment. They are gated rather than granting unmetered underlying work.
NOT_READY = frozenset({
    "browser_run_task", "browser_start_task", "browser_fetch_many",
    "browser_tabs_list", "browser_tab_create", "browser_tab_switch", "browser_tab_close",
    "browser_reload", "browser_find_text", "browser_resize_viewport",
})
ALL_TOOLS = SESSION_REQUIRED | RUN_REQUIRED | SESSION_OPTIONAL | NO_RESOURCE | OWNER_ONLY


class AccessDenied(ValueError):
    pass


def _resource(value):
    if not isinstance(value, str):
        raise AccessDenied("Resource unavailable.")
    try:
        parsed = UUID(value)
    except ValueError:
        raise AccessDenied("Resource unavailable.") from None
    if str(parsed) != value:
        raise AccessDenied("Resource unavailable.")
    return value


@dataclass(frozen=True)
class TenantContext:
    # Construct only after server-side token verification.
    account: str

    def __post_init__(self):
        _account(self.account)


class SandboxTenantGate:
    def __init__(self, ledger: SandboxLedger):
        self.ledger = ledger
        with ledger._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sandbox_resource_ownership (
                kind TEXT NOT NULL CHECK(kind IN ('session','run','profile','workspace')),
                resource_id TEXT NOT NULL,
                owner TEXT NOT NULL REFERENCES accounts(account_id),
                PRIMARY KEY(kind,resource_id))""")

    def bind_created(self, ctx: TenantContext, kind: str, resource_id: str) -> None:
        """Server-only: bind an actual newly created resource before returning its ID."""
        if kind not in {"session", "run", "profile", "workspace"}:
            raise AccessDenied("Resource unavailable.")
        resource_id = _resource(resource_id)
        with self.ledger._transaction() as db:
            self.ledger._ensure_account(db, ctx.account)
            db.execute("""INSERT INTO sandbox_resource_ownership(kind,resource_id,owner)
                       VALUES (?,?,?) ON CONFLICT(kind,resource_id) DO NOTHING""", (kind, resource_id, ctx.account))
            row = db.execute("""SELECT owner FROM sandbox_resource_ownership
                             WHERE kind=? AND resource_id=?""", (kind, resource_id)).fetchone()
            if row[0] != ctx.account:
                raise AccessDenied("Resource unavailable.")

    def require(self, ctx: TenantContext, kind: str, resource_id: str) -> None:
        resource_id = _resource(resource_id)
        with self.ledger._connection() as db:
            found = db.execute("""SELECT 1 FROM sandbox_resource_ownership
                              WHERE kind=? AND resource_id=? AND owner=?""",
                               (kind, resource_id, ctx.account)).fetchone()
        if not found:
            raise AccessDenied("Resource unavailable.")

    def release(self, ctx: TenantContext, kind: str, resource_id: str) -> None:
        resource_id = _resource(resource_id)
        with self.ledger._transaction() as db:
            result = db.execute("""DELETE FROM sandbox_resource_ownership
                                 WHERE kind=? AND resource_id=? AND owner=?""",
                                (kind, resource_id, ctx.account))
            if result.rowcount != 1:
                raise AccessDenied("Resource unavailable.")

    def authorize(self, ctx: TenantContext, name: str, arguments: dict, now: datetime) -> dict:
        """Server-only pre-dispatch check; never pass the returned sandbox plan to production."""
        if not isinstance(name, str) or name not in ALL_TOOLS or name in OWNER_ONLY:
            raise AccessDenied("Tool unavailable.")
        if name in NOT_READY:
            raise AccessDenied("Tool awaits public resource-budget integration.")
        if not isinstance(arguments, dict) or any(k in arguments for k in ("account", "account_id", "owner", "tenant_id")):
            raise AccessDenied("Invalid tool arguments.")
        if name in SESSION_REQUIRED:
            self.require(ctx, "session", arguments.get("session_id"))
        elif name in SESSION_OPTIONAL and arguments.get("session_id", "") != "":
            self.require(ctx, "session", arguments.get("session_id"))
        if name in RUN_REQUIRED:
            self.require(ctx, "run", arguments.get("run_id"))
        if name in FREE_HOUSEKEEPING:
            return {**self.ledger.usage(ctx.account, now), "allowed": True}
        usage = self.ledger.consume(ctx.account, now)
        if not usage["allowed"]:
            raise AccessDenied("Monthly sandbox quota exhausted.")
        return usage
