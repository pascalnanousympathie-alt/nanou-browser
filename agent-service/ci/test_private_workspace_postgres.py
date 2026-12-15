"""Actual dedicated ephemeral PostgreSQL: row-lock atomicity and encrypted reopen."""
from concurrent.futures import ThreadPoolExecutor
import os

import psycopg
import pytest
from cryptography.exceptions import InvalidTag

from private_workspace_store import PostgresWorkspaceStore, reopen

KEY = bytes(range(32))


def test_postgres_encrypted_workspace_reopen_and_concurrency():
    dsn = os.environ["NANOU_TEST_PRIVATE_WORKSPACE_DSN"]

    def invoke(name, **arguments):
        # Test-only local socket connection. Real production config/TLS
        # checks are exercised independently; no insecure runtime switch.
        with psycopg.connect(dsn) as connection:
            assert connection.execute("SELECT current_database(),current_user").fetchone() == (
                "nanou_browser_private_workspace", "nanou_workspace_runtime")
            PostgresWorkspaceStore.verify_identity(connection)
            return PostgresWorkspaceStore.operate_connection(connection, KEY, name, arguments)

    assert invoke("file_list")["files"] == []
    first = invoke("file_create", path="notes/demo.md", text="Synthetic durable evidence")
    assert invoke("file_info", path="notes/demo.md") == first
    assert invoke("file_read", path="notes/demo.md", offset=0)["text"] == "Synthetic durable evidence"
    def modify(i):
        try:
            return invoke("file_write", path="notes/demo.md", revision=first["revision"], text=f"Version {i}")
        except ValueError:
            return {"error": "stale revision"}
    with ThreadPoolExecutor(max_workers=4) as executor:
        changes = list(executor.map(modify, range(8)))
    assert sum("revision" in item for item in changes) == 1
    latest = invoke("file_info", path="notes/demo.md")
    assert latest["revision"] != first["revision"]
    appended = invoke("file_append", path="notes/demo.md", revision=latest["revision"], text="\nTail")
    latest = invoke("file_replace", path="notes/demo.md", revision=appended["revision"], old="Tail", new="Persisted")
    assert invoke("file_read_lines", path="notes/demo.md", start_line=2, count=1)["text"] == "Persisted"
    with psycopg.connect(dsn) as connection:
        before_analysis = connection.execute("SELECT sealed FROM nanou_private_workspace.snapshot WHERE id=1").fetchone()[0]
    assert invoke("file_text_stats", path="notes/demo.md")["lines"] == 2
    assert invoke("file_diff", path="notes/demo.md", other_path="notes/demo.md")["identical"]
    with psycopg.connect(dsn) as connection:
        blob = connection.execute("SELECT sealed FROM nanou_private_workspace.snapshot WHERE id=1").fetchone()[0]
        assert blob == before_analysis
        assert b"notes/demo.md" not in blob and b"Synthetic durable evidence" not in blob
        assert reopen(blob, KEY)._operate("file_info", {"path":"notes/demo.md"}) == latest
        with pytest.raises(InvalidTag):
            reopen(blob, b"z" * 32)
        assert connection.execute("SELECT has_column_privilege(current_user,'nanou_private_workspace.snapshot','sealed','UPDATE'),has_column_privilege(current_user,'nanou_private_workspace.snapshot','id','UPDATE'),has_table_privilege(current_user,'nanou_private_workspace.snapshot','INSERT'),has_table_privilege(current_user,'nanou_private_workspace.snapshot','DELETE'),has_schema_privilege(current_user,'nanou_private_workspace','CREATE')").fetchone() == (True,False,False,False,False)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(dsn) as connection:
            connection.execute("DELETE FROM nanou_private_workspace.snapshot")
    assert invoke("file_info", path="notes/demo.md") == latest
