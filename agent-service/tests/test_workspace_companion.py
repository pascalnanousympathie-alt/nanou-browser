"""Local test workspace only; never touch the owner's actual projects."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

COMPANION = Path(__file__).resolve().parents[1] / "workspace_companion"
sys.path.insert(0, str(COMPANION))
from workspace_access import Workspace, digest, MAX_BYTES


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "hello.py").write_text("print('hello')\n", encoding="utf-8")
    return Workspace(root.resolve())


def test_read_tree_search_and_preview(workspace):
    data = workspace.read("src/hello.py")
    assert data["text"] == "print('hello')\n"
    assert data["sha256"] == digest(data["text"].encode())
    assert any(x["path"] == "src/hello.py" for x in workspace.tree()["entries"])
    assert workspace.search("hello")["matches"][0]["path"] == "src/hello.py"
    result = workspace.preview_write("src/hello.py", "print('updated')\n")
    assert not result["applied"]
    assert result["base_sha256"] == data["sha256"]
    assert "+print('updated')" in result["diff"]
    assert workspace.read("src/hello.py") == data


@pytest.mark.parametrize("path", [
    "../elsewhere.py", "/etc/passwd", "src/../../escape.py", ".git/config",
    ".env", "src/credentials.json", "src/secrets.txt", "src//hello.py",
    "src\\hello.py", "src/./hello.py", "src/key.pem", "src/archive.zip",
])
def test_protected_paths_rejected(workspace, path):
    with pytest.raises(ValueError):
        workspace.read(path)


def test_symlink_hardlink_and_secret_content_rejected(workspace, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("outside scope", encoding="utf-8")
    (workspace.root / "escape.py").symlink_to(outside)
    (workspace.root / "directory").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(OSError):
        workspace.read("escape.py")
    with pytest.raises(OSError):
        workspace.read("directory/outside.py")
    os.link(outside, workspace.root / "hardlink.py")
    with pytest.raises(ValueError):
        workspace.read("hardlink.py")
    (workspace.root / "unsafe.txt").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
    with pytest.raises(ValueError):
        workspace.read("unsafe.txt")
    (workspace.root / "large.txt").write_bytes(b"x" * (MAX_BYTES + 1))
    with pytest.raises(ValueError):
        workspace.read("large.txt")


def test_owner_new_file_never_overwrites(workspace):
    plan = workspace.preview_write("src/new.py", "print('new')\n")
    assert plan["base_sha256"] is None
    with pytest.raises(ValueError):
        workspace.create_owner_approved("src/new.py", "changed", plan["proposed_sha256"])
    result = workspace.create_owner_approved("src/new.py", "print('new')\n", plan["proposed_sha256"])
    assert result["created"]
    assert workspace.read("src/new.py")["sha256"] == plan["proposed_sha256"]
    with pytest.raises(FileExistsError):
        workspace.create_owner_approved("src/new.py", "print('new')\n", plan["proposed_sha256"])
    assert workspace.read("src/new.py")["text"] == "print('new')\n"
    assert not list((workspace.root / "src").glob(".nanou-new-*"))


def test_mcp_tools_are_read_or_preview_only(workspace):
    from mcp_stdio import build_mcp
    import asyncio
    tools = asyncio.run(build_mcp(workspace).list_tools())
    assert {tool.name for tool in tools} == {
        "workspace_tree", "workspace_read", "workspace_search", "workspace_preview_write"
    }
