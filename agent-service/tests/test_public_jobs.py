"""Synthetic static checks. No workspace code or shell execution."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from uuid import uuid4

import pytest

from commercial_store import SandboxLedger, account_id
from public_jobs import StaticJobManager
from public_runtime import PRINCIPAL
from public_workspace import SandboxWorkspace
from tenant_policy import TenantContext


@pytest.fixture(params=["sqlite", "postgres"])
def env(tmp_path, request):
    if request.param == "postgres":
        dsn = os.environ.get("NANOU_TEST_POSTGRES_DSN")
        if not dsn:
            pytest.skip("requires dedicated PostgreSQL test cluster")
        from postgres_sandbox import PostgresSandboxLedger
        def reopen():
            return PostgresSandboxLedger(dsn, pro_price_mga=25000)
    else:
        path = tmp_path / "jobs.sqlite"
        def reopen():
            return SandboxLedger(path, pro_price_mga=25000)
    workspace = SandboxWorkspace(reopen())
    manager = StaticJobManager(workspace)
    a, b = [TenantContext(account_id("https://issuer.example/", str(uuid4()))) for _ in range(2)]
    yield manager, reopen, a, b
    for ctx in (a, b):
        for item in workspace.human_list(ctx)["files"]:
            workspace.human_remove(ctx, item["path"], item["revision"])
        workspace.human_revoke(ctx)
        with workspace.ledger._transaction() as db:
            db.execute("DELETE FROM sandbox_static_jobs WHERE owner_id=?", (ctx.account,))


def invoke(manager, ctx, name, **args):
    reset = PRINCIPAL.set(ctx)
    try:
        return manager.invoke(name, args)
    finally:
        PRINCIPAL.reset(reset)


def plan(manager, ctx, records, jid=None):
    return invoke(manager, ctx, "agent_plan", request_id=jid or str(uuid4()),
                  files=[{k: r[k] for k in ("path", "revision")} for r in records])


def used(manager, ctx):
    return manager.ledger.usage(ctx.account, datetime.now(timezone.utc))["used"]


def test_plan_pause_checkpoint_reopen_and_no_execution(env):
    manager, reopen, a, b = env
    workspace = manager.workspace
    py = workspace.human_upload(a, "demo.py", b"raise RuntimeError('never execute this')\n")
    js = workspace.human_upload(a, "demo.json", b'{"demo": true}')
    assert "error" in plan(manager, a, [py])
    workspace.human_grant(a)
    job = plan(manager, a, [py, js])
    jid = job["job_id"]
    assert job["status"] == "planned" and job["total_steps"] == 2
    assert plan(manager, a, [py, js], jid) == job
    assert "error" in plan(manager, a, [js], jid)
    assert "error" in plan(manager, a, [py])
    assert not manager.tick()
    assert used(manager, a) == 0
    assert invoke(manager, a, "agent_resume", job_id=jid)["status"] == "queued"
    assert manager.tick()
    assert used(manager, a) == 1
    cp = invoke(manager, a, "agent_checkpoint", job_id=jid)
    assert cp["completed_steps"] == 1 and cp["results"][0]["ok"]
    assert "never execute this" not in str(cp)
    assert invoke(manager, a, "agent_pause", job_id=jid)["status"] == "paused"
    assert not manager.tick()
    reopened = StaticJobManager(SandboxWorkspace(reopen()))
    assert invoke(reopened, a, "agent_checkpoint", job_id=jid)["results"] == cp["results"]
    assert invoke(reopened, a, "agent_resume", job_id=jid)["status"] == "queued"
    assert reopened.tick()
    assert not reopened.tick()
    final = invoke(reopened, a, "agent_checkpoint", job_id=jid)
    assert final["status"] == "completed" and final["completed_steps"] == 2
    assert used(manager, a) == 2
    assert all(x["ok"] for x in final["results"])
    assert invoke(manager, a, "agent_history")["jobs"][0]["job_id"] == jid
    for name in ("agent_progress", "agent_checkpoint", "agent_resume", "agent_pause", "agent_cancel"):
        assert "error" in invoke(manager, b, name, job_id=jid)
    assert invoke(manager, b, "agent_history")["jobs"] == []
    assert used(manager, b) == 0


def test_grant_epoch_revocation_and_revision_changes(env):
    manager, _, a, _ = env
    w = manager.workspace
    row = w.human_upload(a, "demo.py", b"print(1)")
    w.human_grant(a)
    jid = plan(manager, a, [row])["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    # Revocation and fresh grant in the same second must not revive an old job.
    w.human_revoke(a)
    w.human_grant(a)
    assert manager.tick()
    assert invoke(manager, a, "agent_progress", job_id=jid)["reason"] == "grant_changed"
    assert "error" in invoke(manager, a, "agent_checkpoint", job_id=jid)
    assert used(manager, a) == 0
    jid = plan(manager, a, [row])["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    reset = PRINCIPAL.set(a)
    try:
        changed = w.invoke("file_write", {"path": row["path"], "revision": row["revision"], "text": "print(2)"})
    finally:
        PRINCIPAL.reset(reset)
    assert changed["revision"] != row["revision"]
    assert manager.tick()
    assert invoke(manager, a, "agent_progress", job_id=jid)["reason"] == "file_changed"
    assert used(manager, a) == 1


def test_failed_diagnostics_continue_and_safe_results(env):
    manager, _, a, _ = env
    w = manager.workspace
    files = [w.human_upload(a, "bad.py", b"def broken(:\n"),
             w.human_upload(a, "bad.json", b'{"duplicate":1,"duplicate":2}'),
             w.human_upload(a, "note.txt", b"hello\nworld")]
    w.human_grant(a)
    jid = plan(manager, a, files)["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    assert all(manager.tick() for _ in files)
    cp = invoke(manager, a, "agent_checkpoint", job_id=jid)
    assert cp["status"] == "failed" and cp["reason"] == "static_check_failed"
    assert [r["ok"] for r in cp["results"]] == [False, False, True]
    assert cp["results"][0]["line"] == 1
    assert cp["results"][1]["code"] == "invalid_or_too_complex"
    assert cp["results"][2]["lines"] == 2
    assert "def broken" not in str(cp) and "hello" not in str(cp)
    assert used(manager, a) == 3


def test_quota_expiry_cancel_and_unapproved_scheduler(env):
    manager, _, a, _ = env
    w = manager.workspace
    row = w.human_upload(a, "demo.py", b"print(1)")
    w.human_grant(a)
    jid = plan(manager, a, [row])["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    reset = PRINCIPAL.set(a)
    try:
        with pytest.raises(ValueError):
            manager.tick()
    finally:
        PRINCIPAL.reset(reset)
    with manager.ledger._transaction() as db:
        db.execute("UPDATE sandbox_static_jobs SET deadline=0 WHERE owner_id=? AND job_id=?", (a.account, jid))
    assert not manager.tick()
    assert invoke(manager, a, "agent_progress", job_id=jid)["status"] == "expired"
    jid = plan(manager, a, [row])["job_id"]
    assert invoke(manager, a, "agent_cancel", job_id=jid)["status"] == "cancelled"
    assert invoke(manager, a, "agent_resume", job_id=jid)["status"] == "cancelled"
    jid = plan(manager, a, [row])["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with manager.ledger._transaction() as db:
        db.execute("INSERT INTO monthly_usage(account_id,month,used) VALUES (?,?,?)", (a.account, month, 1000))
    assert manager.tick()
    assert invoke(manager, a, "agent_progress", job_id=jid)["reason"] == "quota_exhausted"
    assert used(manager, a) == 1000


def test_atomic_concurrent_ticks_and_reopen_queued(env):
    manager, reopen, a, _ = env
    w = manager.workspace
    files = [w.human_upload(a, f"file-{i}.json", b'{"demo":1}') for i in range(4)]
    w.human_grant(a)
    jid = plan(manager, a, files)["job_id"]
    invoke(manager, a, "agent_resume", job_id=jid)
    reopened = StaticJobManager(SandboxWorkspace(reopen()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: (manager if i % 2 else reopened).tick(), range(10)))
    assert sum(results) == 4
    cp = invoke(reopened, a, "agent_checkpoint", job_id=jid)
    assert cp["status"] == "completed"
    assert [r["step"] for r in cp["results"]] == [1, 2, 3, 4]
    assert used(manager, a) == 4


def test_path_size_and_plan_validation(env):
    manager, _, a, b = env
    w = manager.workspace
    row = w.human_upload(a, "x.txt", b"demo")
    large = w.human_upload(a, "large.py", b"x" * 16385)
    binary = w.human_upload(a, "file.pdf", b"opaque")
    w.human_grant(a)
    w.human_grant(b)
    for files in ([large], [binary], [row, row], [], [dict(row, revision=str(uuid4()))]):
        assert "error" in plan(manager, a, files)
    assert "error" in plan(manager, b, [row])
    assert "error" in invoke(manager, a, "agent_plan", files=[{"path":"../x.txt","revision":row["revision"]}], request_id=str(uuid4()))
    assert "error" in plan(manager, a, [row], jid="invalid")
    assert used(manager, a) == 0


def test_report_export_atomic_and_no_overwrite(env):
    import json
    manager, _, a, b = env
    w = manager.workspace
    row = w.human_upload(a, "demo.py", b"raise RuntimeError('never execute')")
    w.human_grant(a)
    jid = plan(manager, a, [row])["job_id"]
    assert "error" in invoke(manager, a, "artifact_export", job_id=jid, path="report.json")
    invoke(manager, a, "agent_resume", job_id=jid)
    assert manager.tick()
    assert "error" in invoke(manager, b, "artifact_export", job_id=jid, path="report.json")
    assert "error" in invoke(manager, a, "artifact_export", job_id=jid, path="report.pdf")
    report = invoke(manager, a, "artifact_export", job_id=jid, path="report.json")
    assert report["path"] == "report.json"
    payload = w.human_download(a, "report.json")[1]
    assert json.loads(payload)["execution"] == "static_checks_only"
    assert b"never execute" not in payload
    assert invoke(manager, a, "artifact_export", job_id=jid, path="report.md")["path"] == "report.md"
    markdown = w.human_download(a, "report.md")[1]
    assert markdown.startswith(b"# Nanou static-check report\n\n")
    assert b"| 1 | demo.py | python_syntax | OK |" in markdown
    assert "error" in invoke(manager, a, "artifact_export", job_id=jid, path="report.json")
    assert used(manager, a) == 3
    w.human_revoke(a)
    w.human_grant(a)
    assert "error" in invoke(manager, a, "artifact_export", job_id=jid, path="again.md")


def test_worker_stops_after_three_transaction_failures(tmp_path, monkeypatch):
    import asyncio
    w = SandboxWorkspace(SandboxLedger(tmp_path / "retry.sqlite", pro_price_mga=25000))
    manager = StaticJobManager(w)
    calls = []

    def unavailable():
        calls.append(1)
        raise RuntimeError("synthetic unavailable")

    async def immediate_wait(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(manager, "tick", unavailable)
    monkeypatch.setattr("public_jobs.asyncio.wait_for", immediate_wait)
    async def exercise():
        await manager.run(asyncio.Event())
    asyncio.run(exercise())
    assert len(calls) == 3
