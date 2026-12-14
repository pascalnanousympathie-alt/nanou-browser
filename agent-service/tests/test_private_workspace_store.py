import base64
import json
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidTag

import private_workspace as ws
import private_workspace_store as store


KEY = bytes(range(32))
ENCODED = base64.urlsafe_b64encode(KEY).decode("ascii")
DSN = "postgresql://nanou_workspace_runtime:synthetic-only@db.example/nanou_browser_private_workspace?sslmode=verify-full"


def test_sealed_snapshot_roundtrip_and_tamper():
    w = ws.PrivateWorkspace()
    original = w._operate("file_create", {"path": "notes/demo.md", "text": "Synthetic content"})
    sealed = store.seal(w, KEY)
    assert b"Synthetic content" not in sealed and b"notes/demo.md" not in sealed
    assert sealed != store.seal(w, KEY)
    reopened = store.reopen(sealed, KEY)
    assert reopened._operate("file_info", {"path": "notes/demo.md"}) == original
    assert reopened._operate("file_read", {"path": "notes/demo.md", "offset": 0})["text"] == "Synthetic content"
    with pytest.raises(InvalidTag):
        store.reopen(sealed[:-1] + bytes([sealed[-1] ^ 1]), KEY)
    with pytest.raises(InvalidTag):
        store.reopen(sealed, b"x" * 32)


def test_dedicated_configuration():
    assert store.parse_key(ENCODED) == KEY
    assert store.validate_dsn(DSN) == DSN
    actual_style = DSN.replace("db.example", "ep-restored-neon-pooler.example")
    assert store.validate_dsn(actual_style) == actual_style
    for dsn in (DSN.replace("private_workspace", "sandbox_papi_webhook"),
                DSN.replace("verify-full", "require"),
                DSN.replace("nanou_workspace_runtime", "postgres"),
                DSN + "&options=-csearch_path=public",
                "", "host=db.example dbname=nanou_browser_private_workspace"):
        with pytest.raises(ValueError):
            store.validate_dsn(dsn)
    for key in ("", "x" * 44, ENCODED[:-1], ENCODED[:-1] + "A"):
        with pytest.raises(ValueError):
            store.parse_key(key)


def test_no_plaintext_or_volatile_fallback(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_STORAGE", "postgres")
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_DATABASE_URL", raising=False)
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY", raising=False)
    w = ws.PrivateWorkspace()
    assert "error" in w.invoke("file_create", {"path": "new.txt", "text": "Not stored"})
    assert w._files == {}
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_DATABASE_URL", DSN)
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY", ENCODED)
    def unavailable(*args, **kwargs):
        raise store.psycopg.OperationalError("synthetic private connection diagnostic")
    monkeypatch.setattr(store.psycopg, "connect", unavailable)
    result = w.invoke("file_create", {"path": "new.txt", "text": "Not stored"})
    assert "no volatile fallback" in result["error"]
    assert "diagnostic" not in result["error"] and w._files == {}
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_STORAGE", "volatile")
    assert "error" in w.invoke("file_list", {})


def test_wrong_tls_and_role_denied():
    c = SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=False))
    with pytest.raises(ValueError):
        store.PostgresWorkspaceStore.verify_connection(c)
    c.pgconn.ssl_in_use = True
    c.execute = lambda *args: SimpleNamespace(fetchone=lambda: ("wrong-db",))
    with pytest.raises(ValueError):
        store.PostgresWorkspaceStore.verify_connection(c)
