"""Owner-reviewed replacement tests use only temporary synthetic projects."""
import fcntl
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace_companion"))
from workspace_access import Workspace, digest


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    target = root / "src" / "demo.py"
    target.write_text("print('old')\n", encoding="utf-8")
    target.chmod(0o750)
    return Workspace(root.resolve()), target


def test_reviewed_replacement_reopens_and_preserves_mode(project):
    workspace, target = project
    plan = workspace.preview_write("src/demo.py", "print('new')\n")
    assert not plan["applied"]
    result = workspace.replace_owner_approved(
        plan["path"], "print('new')\n", plan["base_sha256"], plan["proposed_sha256"]
    )
    assert result == {"path": plan["path"], "sha256": plan["proposed_sha256"], "changed": True}
    assert target.read_text() == "print('new')\n"
    assert target.stat().st_mode & 0o777 == 0o750
    assert workspace.read(plan["path"])["sha256"] == result["sha256"]
    assert not list(target.parent.glob(".nanou-edit-*"))


def test_stale_base_never_overwrites_user_edit(project):
    workspace, target = project
    plan = workspace.preview_write("src/demo.py", "print('new')\n")
    target.write_text("print('owner edit')\n")
    with pytest.raises(ValueError, match="Base changed"):
        workspace.replace_owner_approved(
            plan["path"], "print('new')\n", plan["base_sha256"], plan["proposed_sha256"]
        )
    assert target.read_text() == "print('owner edit')\n"
    assert not list(target.parent.glob(".nanou-edit-*"))


def test_stale_proposed_digest_and_unchanged_content(project):
    workspace, target = project
    old = workspace.read("src/demo.py")
    with pytest.raises(ValueError, match="Proposed content changed"):
        workspace.replace_owner_approved(old["path"], "different", old["sha256"], old["sha256"])
    result = workspace.replace_owner_approved(old["path"], old["text"], old["sha256"], old["sha256"])
    assert result["changed"] is False
    assert target.read_text() == old["text"]


def test_lock_and_links_rejected(project, tmp_path):
    workspace, target = project
    base = workspace.read("src/demo.py")["sha256"]
    changed = digest(b"changed")
    with target.open("rb") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            workspace.replace_owner_approved("src/demo.py", "changed", base, changed)
    outside = tmp_path / "outside.py"
    outside.write_text("outside")
    symlink = target.parent / "link.py"
    symlink.symlink_to(outside)
    with pytest.raises(OSError):
        workspace.replace_owner_approved("src/link.py", "changed", digest(b"outside"), changed)
    hardlink = target.parent / "hard.py"
    os.link(outside, hardlink)
    with pytest.raises(ValueError):
        workspace.replace_owner_approved("src/hard.py", "changed", digest(b"outside"), changed)
    assert outside.read_text() == "outside"
    assert target.read_text() == "print('old')\n"


def test_rejects_writable_protected_and_missing_files(project):
    workspace, target = project
    base = workspace.read("src/demo.py")["sha256"]
    target.chmod(0o666)
    with pytest.raises(ValueError):
        workspace.replace_owner_approved("src/demo.py", "changed", base, digest(b"changed"))
    with pytest.raises(ValueError):
        workspace.replace_owner_approved("../outside.py", "changed", base, digest(b"changed"))
    with pytest.raises(ValueError):
        workspace.replace_owner_approved(".env", "changed", base, digest(b"changed"))
    with pytest.raises(FileNotFoundError):
        workspace.replace_owner_approved("src/missing.py", "changed", base, digest(b"changed"))
    assert target.read_text() == "print('old')\n"


def test_failed_replace_cleans_temporary_without_touching_target(project, monkeypatch):
    workspace, target = project
    base = workspace.read("src/demo.py")["sha256"]

    def fail(*args, **kwargs):
        raise OSError("synthetic failure before rename")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="synthetic failure"):
        workspace.replace_owner_approved("src/demo.py", "changed", base, digest(b"changed"))
    assert target.read_text() == "print('old')\n"
    assert not list(target.parent.glob(".nanou-edit-*"))
