"""Isolated virtual files only; no local user files or real credentials."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from uuid import uuid4

import pytest

from commercial_store import SandboxLedger, account_id
from public_runtime import PRINCIPAL
from public_workspace import SandboxWorkspace, MAX_FILE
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
        path = tmp_path / "workspace.sqlite"
        def reopen():
            return SandboxLedger(path, pro_price_mga=25000)
    ledger = reopen()
    a, b = [TenantContext(account_id("https://issuer.example/", str(uuid4()))) for _ in range(2)]
    store = SandboxWorkspace(ledger)
    yield store, reopen, a, b
    # Only synthetic rows owned by this fixture; keep other test accounts intact.
    for ctx in (a, b):
        for row in store.human_list(ctx)["files"]:
            store.human_remove(ctx, row["path"], row["revision"])
        store.human_revoke(ctx)


def invoke(store, ctx, name, **args):
    reset = PRINCIPAL.set(ctx)
    try:
        return store.invoke(name, args)
    finally:
        PRINCIPAL.reset(reset)


def used(store, ctx):
    return store.ledger.usage(ctx.account, datetime.now(timezone.utc))["used"]


def test_private_upload_and_grant_revoke_reopen(env):
    store, reopen, a, b = env
    original = store.human_upload(a, "notes/demo.txt", b"test line\nhello")
    assert store.human_list(a)["files"] == [original]
    assert store.human_list(b)["files"] == []
    assert "error" in store.invoke("file_list", {})
    assert "error" in invoke(store, a, "file_list")
    store.human_grant(a)
    assert invoke(store, a, "file_read", path="notes/demo.txt", offset=0)["text"] == "test line\nhello"
    assert used(store, a) == 1
    store.human_grant(b)
    assert invoke(store, b, "file_list")["files"] == []
    assert "error" in invoke(store, b, "file_read", path="notes/demo.txt", offset=0)
    assert used(store, b) == 1
    reopened = SandboxWorkspace(reopen())
    assert reopened.human_download(a, "notes/demo.txt") == (original, b"test line\nhello")
    assert invoke(reopened, a, "file_info", path="notes/demo.txt") == original
    reopened.human_upload(a, "private-test.txt", b"new synthetic data")
    assert "error" in invoke(store, a, "file_list")
    reopened.human_grant(a)
    reopened.human_revoke(a)
    assert "error" in invoke(store, a, "file_list")


def test_all_mutations_revision_search_and_no_overwrite(env):
    store, _, a, b = env
    store.human_grant(a)
    first = invoke(store, a, "file_create", path="src/demo.py", text="print('first')")
    assert first["text"] is True
    assert "error" in invoke(store, a, "file_create", path="src/demo.py", text="replacement")
    changed = invoke(store, a, "file_write", path="src/demo.py", revision=first["revision"], text="print('second')")
    assert changed["revision"] != first["revision"]
    assert "error" in invoke(store, a, "file_write", path="src/demo.py", revision=first["revision"], text="stale")
    copied = invoke(store, a, "file_copy", path="src/demo.py", revision=changed["revision"], destination="copy.py")
    assert copied["sha256"] == changed["sha256"]
    moved = invoke(store, a, "file_move", path="copy.py", revision=copied["revision"], destination="archive/moved.py")
    assert moved["revision"] != copied["revision"]
    assert "error" in invoke(store, a, "file_info", path="copy.py")
    assert "error" in invoke(store, a, "file_move", path="archive/moved.py", revision=moved["revision"], destination="src/demo.py")
    hits = invoke(store, a, "file_search", query="second")["matches"]
    assert {x["path"] for x in hits} == {"src/demo.py", "archive/moved.py"}
    assert used(store, a) == 5
    assert store.human_list(b)["files"] == []
    with pytest.raises(ValueError):
        store.human_remove(a, "src/demo.py", first["revision"])
    store.human_remove(a, "src/demo.py", changed["revision"])
    assert "error" in invoke(store, a, "file_list")


def test_protected_paths_data_and_binary_boundary(env):
    store, _, a, _, = env
    for path in ("../demo.txt", "/etc/test.txt", ".env", ".git/demo.txt", "keys/secret.txt",
                 "passwords.txt", "nested\\demo.txt", "C:/demo.txt", "a//b.txt",
                 "demo.txt.", "a.exe", "a.zip"):
        with pytest.raises(ValueError):
            store.human_upload(a, path, b"synthetic")
    with pytest.raises(ValueError):
        store.human_upload(a, "demo.txt", b"password = 'synthetic-test-long-value'")
    with pytest.raises(ValueError):
        store.human_upload(a, "demo.txt", b"\xff")
    with pytest.raises(ValueError):
        store.human_upload(a, "demo.pdf", b"x" * (MAX_FILE + 1))
    doc = b"synthetic binary fixture\x00\xff"
    binary = store.human_upload(a, "demo.pdf", doc)
    assert not binary["text"]
    assert store.human_download(a, "demo.pdf")[1] == doc
    store.human_grant(a)
    assert "error" in invoke(store, a, "file_read", path="demo.pdf", offset=0)
    assert "error" in invoke(store, a, "file_create", path="new.pdf", text="not allowed")
    assert "error" in invoke(store, a, "file_move", path="demo.pdf", revision=binary["revision"], destination="demo.txt")
    assert "error" in invoke(store, a, "file_create", path="x.txt", text="x" * 16385)
    assert used(store, a) == 0
    reset = PRINCIPAL.set(a)
    try:
        with pytest.raises(ValueError):
            store.human_grant(a)
        with pytest.raises(ValueError):
            store.human_download(a, "demo.pdf")
    finally:
        PRINCIPAL.reset(reset)


def test_capacity_and_path_conflicts(env, monkeypatch):
    import public_workspace as ws
    store, _, a, b = env
    monkeypatch.setattr(ws, "MAX_FILES", 2)
    monkeypatch.setattr(ws, "MAX_TOTAL", 12)
    store.human_upload(a, "a.txt", b"123456")
    with pytest.raises(ValueError):
        store.human_upload(a, "a.txt/nested.txt", b"x")
    with pytest.raises(ValueError):
        store.human_upload(a, "b.txt", b"1234567")
    store.human_upload(a, "b.txt", b"123456")
    store.human_grant(a)
    assert "error" in invoke(store, a, "file_create", path="c.txt", text="")
    assert used(store, a) == 0
    store.human_upload(b, "b.txt", b"other")
    assert len(store.human_list(b)["files"]) == 1


def test_expired_grant_and_quota_atomicity(env):
    store, _, a, _ = env
    store.human_grant(a)
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with store.ledger._transaction() as db:
        db.execute("UPDATE sandbox_workspace_grants SET expires_at=0 WHERE owner_id=?", (a.account,))
    assert "error" in invoke(store, a, "file_create", path="x.txt", text="never written")
    store.human_grant(a)
    with store.ledger._transaction() as db:
        db.execute("INSERT INTO monthly_usage(account_id,month,used) VALUES (?,?,?)", (a.account, month, 999))
    assert "error" in invoke(store, a, "file_create", path="../x.txt", text="bad")
    assert used(store, a) == 999
    assert invoke(store, a, "file_create", path="x.txt", text="allowed")["path"] == "x.txt"
    assert "quota" in invoke(store, a, "file_write", path="x.txt", revision="wrong", text="denied")["error"].lower()
    assert store.human_download(a, "x.txt")[1] == b"allowed"
    assert used(store, a) == 1000


def test_concurrent_write_compare_and_swap(env):
    store, _, a, _ = env
    original = store.human_upload(a, "race.txt", b"initial")
    store.human_grant(a)
    def update(i):
        return invoke(store, a, "file_write", path="race.txt", revision=original["revision"], text=f"version-{i}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(update, range(8)))
    assert sum("revision" in r for r in results) == 1
    assert used(store, a) == 1
    assert store.human_download(a, "race.txt")[1].startswith(b"version-")
