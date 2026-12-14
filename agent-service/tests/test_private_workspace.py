"""Synthetic generated workspace tests: no host file or credential access."""
from concurrent.futures import ThreadPoolExecutor
import hashlib

import pytest
import private_workspace as module


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "true")
    return module.PrivateWorkspace()


def call(workspace, name, **args):
    return workspace.invoke(name, args)


def test_default_disabled_and_no_import(monkeypatch):
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_ENABLED", raising=False)
    store = module.PrivateWorkspace()
    assert "error" in call(store, "file_list")
    assert "error" in call(store, "file_create", path="demo.txt", text="denied")
    monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "true")
    assert call(store, "file_list")["files"] == []
    assert call(store, "file_list")["storage"] == "volatile"


def test_create_read_write_copy_move_search(workspace):
    first = call(workspace, "file_create", path="src/demo.py", text="print('first')")
    assert first["sha256"] == hashlib.sha256(b"print('first')").hexdigest()
    assert call(workspace, "file_info", path="src/demo.py") == first
    assert call(workspace, "file_read", path="src/demo.py", offset=0)["text"] == "print('first')"
    assert "error" in call(workspace, "file_create", path="src/demo.py", text="overwrite")
    changed = call(workspace, "file_write", path="src/demo.py", revision=first["revision"], text="print('second')")
    assert changed["revision"] != first["revision"]
    assert "error" in call(workspace, "file_write", path="src/demo.py", revision=first["revision"], text="stale")
    copied = call(workspace, "file_copy", path="src/demo.py", revision=changed["revision"], destination="copy.py")
    assert copied["sha256"] == changed["sha256"]
    moved = call(workspace, "file_move", path="copy.py", revision=copied["revision"], destination="archive/moved.py")
    assert moved["revision"] != copied["revision"]
    assert "error" in call(workspace, "file_info", path="copy.py")
    assert "error" in call(workspace, "file_move", path="archive/moved.py", revision=moved["revision"], destination="src/demo.py")
    assert {x["path"] for x in call(workspace, "file_search", query="second")["matches"]} == {"src/demo.py", "archive/moved.py"}
    assert module.PrivateWorkspace().invoke("file_list", {})["files"] == []


@pytest.mark.parametrize("path", ["../demo.txt", "/etc/test.txt", ".env", ".git/demo.txt", "keys/secret.txt", "passwords.txt", "nested\\demo.txt", "C:/demo.txt", "a//b.txt", "demo.txt.", "a.exe", "a.zip", "a.pdf"])
def test_path_and_binary_denial(workspace, path):
    assert "error" in call(workspace, "file_create", path=path, text="synthetic")
    assert "error" in call(workspace, "file_read", path=path, offset=0)


def test_limits_secret_patterns_and_invalid_arguments(workspace, monkeypatch):
    assert "error" in call(workspace, "file_create", path="demo.txt", text="password = 'synthetic-test-long-value'")
    assert "error" in call(workspace, "file_create", path="demo.txt", text="\x00")
    assert "error" in call(workspace, "file_create", path="demo.txt", text="x" * (module.MAX_FILE+1))
    assert "error" in call(workspace, "file_create", path="demo.txt", text="é" * module.MAX_FILE)
    monkeypatch.setattr(module, "MAX_FILES", 2)
    monkeypatch.setattr(module, "MAX_TOTAL", 12)
    a = call(workspace, "file_create", path="a.txt", text="123456")
    assert "error" in call(workspace, "file_create", path="a.txt/nested.txt", text="x")
    assert "error" in call(workspace, "file_create", path="b.txt", text="1234567")
    b = call(workspace, "file_create", path="b.txt", text="123456")
    assert "error" in call(workspace, "file_create", path="c.txt", text="")
    assert "error" in call(workspace, "file_copy", path="a.txt", revision=a["revision"], destination="copy.txt")
    assert "error" in call(workspace, "file_write", path="b.txt", revision=b["revision"], text="1234567")
    assert call(workspace, "file_info", path="b.txt") == b
    assert "error" in call(workspace, "file_read", path="a.txt", offset=True)
    assert "error" in workspace.invoke("file_list", {"owner": "another"})
    assert "error" in workspace.invoke("file_delete", {})
    assert "error" in call(workspace, "file_search", query="\n")


def test_bounded_read_search(workspace):
    value = "line\n" * 2000
    meta = call(workspace, "file_create", path="lines.txt", text=value)
    first = call(workspace, "file_read", path="lines.txt", offset=0)
    second = call(workspace, "file_read", path="lines.txt", offset=first["next_offset"])
    assert first["text"] + second["text"] == value and second["next_offset"] is None
    assert first["revision"] == second["revision"] == meta["revision"]
    found = call(workspace, "file_search", query="line")
    assert len(found["matches"]) == 20 and found["truncated"]


def test_concurrent_revision_checks(workspace):
    first = call(workspace, "file_create", path="race.txt", text="initial")
    def change(i):
        return call(workspace, "file_write", path="race.txt", revision=first["revision"], text=f"version-{i}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(change, range(8)))
    assert sum("revision" in row for row in results) == 1
    assert call(workspace, "file_read", path="race.txt", offset=0)["text"].startswith("version-")


def test_revision_edits_and_lines(workspace):
    first = call(workspace, "file_create", path="src/app.py", text="first\nsecond\n")
    appended = call(workspace, "file_append", path="src/app.py", revision=first["revision"], text="third\n")
    assert appended["revision"] != first["revision"]
    assert "error" in call(workspace, "file_append", path="src/app.py", revision=first["revision"], text="stale")
    changed = call(workspace, "file_replace", path="src/app.py", revision=appended["revision"], old="second", new="updated")
    assert "error" in call(workspace, "file_replace", path="src/app.py", revision=changed["revision"], old="", new="x")
    assert "error" in call(workspace, "file_replace", path="src/app.py", revision=changed["revision"], old="t", new="x")
    assert "error" in call(workspace, "file_append", path="src/app.py", revision=changed["revision"], text="x"*module.MAX_FILE)
    part = call(workspace, "file_read_lines", path="src/app.py", start_line=2, count=1)
    assert part["text"] == "updated\n" and part["next_line"] == 3 and part["line_count"] == 3
    assert call(workspace, "file_read_lines", path="src/app.py", start_line=3, count=200)["next_line"] is None
    assert "error" in call(workspace, "file_read_lines", path="src/app.py", start_line=True, count=1)
    assert call(workspace, "file_info", path="src/app.py") == changed
