from datetime import datetime, timezone
from uuid import uuid4
import ast
from pathlib import Path
import sqlite3

import pytest

from commercial_store import SandboxLedger, account_id
from tenant_policy import (
    ALL_TOOLS, OWNER_ONLY, NOT_READY, AccessDenied, SandboxTenantGate, TenantContext,
)

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
A = TenantContext(account_id("https://issuer.example/", "a"))
B = TenantContext(account_id("https://issuer.example/", "b"))


@pytest.fixture
def gate(tmp_path):
    return SandboxTenantGate(SandboxLedger(tmp_path / "synthetic.sqlite", pro_price_mga=25000))


def test_policy_covers_exact_server_tool_set():
    source = ast.parse((Path(__file__).parents[1] / "server.py").read_text())
    tools = {
        node.name for node in source.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(
            isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
            and isinstance(d.func.value, ast.Name) and d.func.value.id == "mcp" and d.func.attr == "tool"
            for d in node.decorator_list
        )
    }
    assert len(ALL_TOOLS) == 32
    assert ALL_TOOLS == tools


@pytest.mark.parametrize("kind", ["session", "run", "profile", "workspace"])
def test_resource_ownership_and_reopen(gate, kind):
    resource = str(uuid4())
    gate.bind_created(A, kind, resource)
    gate.require(A, kind, resource)
    reopened = SandboxTenantGate(SandboxLedger(gate.ledger.path, pro_price_mga=25000))
    reopened.require(A, kind, resource)
    with pytest.raises(AccessDenied):
        reopened.require(B, kind, resource)
    with pytest.raises(AccessDenied):
        reopened.bind_created(B, kind, resource)
    with pytest.raises(AccessDenied):
        reopened.release(B, kind, resource)
    reopened.release(A, kind, resource)
    with pytest.raises(AccessDenied):
        reopened.require(A, kind, resource)


def test_cross_tenant_denial_does_not_spend_quota(gate):
    session = str(uuid4())
    gate.bind_created(A, "session", session)
    with pytest.raises(AccessDenied):
        gate.authorize(B, "browser_snapshot", {"session_id": session}, NOW)
    assert gate.ledger.usage(B.account, NOW)["used"] == 0
    assert gate.authorize(A, "browser_snapshot", {"session_id": session}, NOW)["remaining"] == 999


def test_no_owner_credential_access_or_unmetered_agent(gate):
    for name in OWNER_ONLY | NOT_READY | {"unknown"}:
        with pytest.raises(AccessDenied):
            gate.authorize(A, name, {}, NOW)
    assert gate.ledger.usage(A.account, NOW)["used"] == 0


def test_cannot_choose_another_tenant_in_args(gate):
    with pytest.raises(AccessDenied):
        gate.authorize(A, "browser_search", {"account_id": B.account}, NOW)


def test_ui_session_and_run_are_not_id_bearer_capabilities(gate):
    session, run = str(uuid4()), str(uuid4())
    gate.bind_created(A, "session", session)
    gate.bind_created(A, "run", run)
    for name, args in (
        ("browser_open_ui", {"session_id": session}),
        ("browser_task_status", {"run_id": run}),
        ("browser_task_cancel", {"run_id": run}),
        ("browser_session_close", {"session_id": session}),
    ):
        with pytest.raises(AccessDenied):
            gate.authorize(B, name, args, NOW)
    assert gate.authorize(A, "browser_open_ui", {}, NOW)["allowed"]
    assert gate.authorize(A, "browser_task_status", {"run_id": run}, NOW)["allowed"]


def test_cleanup_remains_available_after_quota_exhaustion(gate):
    session = str(uuid4())
    gate.bind_created(A, "session", session)
    gate.ledger.consume(A.account, NOW)
    with sqlite3.connect(gate.ledger.path) as db:
        db.execute("UPDATE monthly_usage SET used=1000 WHERE account_id=?", (A.account,))
    with pytest.raises(AccessDenied):
        gate.authorize(A, "browser_click", {"session_id": session, "target": "button"}, NOW)
    assert gate.authorize(A, "browser_session_close", {"session_id": session}, NOW)["allowed"]
    assert gate.ledger.usage(A.account, NOW)["used"] == 1000


def test_malformed_resource_id_denied(gate):
    for value in (None, [], "invalid", ""):
        with pytest.raises(AccessDenied):
            gate.authorize(A, "browser_navigate", {"session_id": value}, NOW)
