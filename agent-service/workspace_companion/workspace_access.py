"""Local-only workspace companion. Never mount this into the cloud browser."""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

MAX_BYTES = 128 * 1024
MAX_ENTRIES = 250
SUFFIXES = {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".scss",
            ".json", ".md", ".txt", ".yaml", ".yml", ".toml", ".xml", ".kt",
            ".java", ".gradle", ".sql", ".sh", ".rs", ".go"}
BLOCKED = {"node_modules", "vendor", "secrets", "credentials", "build", "dist",
           "target", "__pycache__", "private", "keys", "keystore"}
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:github_pat_|gh[pousr]_|sk-(?:proj-|live-|test-)?|sb_secret_|AKIA)[A-Za-z0-9_-]{16,}|"
    r"(?i:\b(?:password|api[_-]?key|client[_-]?secret|access[_-]?token|refresh[_-]?token)"
    r"\s*[:=]\s*['\"])[^'\"\n]{12,}['\"]"
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_segment(value: str) -> bool:
    low = value.casefold()
    return bool(
        value and not value.startswith(".") and len(value) <= 150
        and low not in BLOCKED
        and not any(x in low for x in ("secret", "credential", "password", "private_key", "keystore"))
        and not any(x in value for x in ("/", "\\", ":"))
        and not any(ord(c) < 32 or ord(c) == 127 for c in value)
    )


def _parts(path: str, file: bool = True) -> tuple[str, ...]:
    if not isinstance(path, str) or len(path) > 600 or not path:
        raise ValueError("Use a non-empty relative workspace path.")
    parts = tuple(path.split("/"))
    if len(parts) > 12 or not all(_safe_segment(p) for p in parts):
        raise ValueError("Path is outside the allowed workspace or protected.")
    if file and PurePosixPath(parts[-1]).suffix.lower() not in SUFFIXES:
        raise ValueError("File type is not an allowed text/code format.")
    return parts


def _check_text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ValueError("File exceeds the text size limit.")
    value = data.decode("utf-8")
    if "\x00" in value or SECRET.search(value):
        raise ValueError("Protected or non-text content cannot be exposed.")
    return value


class Workspace:
    """Root is chosen locally by the owner; MCP clients cannot change it."""

    def __init__(self, root: str | Path):
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
            raise RuntimeError("This initial companion requires POSIX dir-fd support.")
        p = Path(root)
        if not p.is_absolute():
            raise ValueError("Owner must configure an absolute workspace root.")
        resolved = p.resolve(strict=True)
        home = Path.home().resolve()
        if resolved != p or not resolved.is_dir() or resolved == home or resolved in home.parents:
            raise ValueError("Select a canonical project directory, not a home/system root.")
        self.root = resolved

    @contextmanager
    def _directory(self, parts=()):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        # Walk from the filesystem root using dir-fds and no-follow at
        # every segment, not just the final filename.
        # Android allows traversal but not listing of system ancestors.
        # Keep a readable descriptor only for the final directory (list/fsync).
        traverse = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW
        segments = (*self.root.parts[1:], *parts)
        fd = os.open("/", traverse)
        try:
            for index, part in enumerate(segments):
                mode = flags if index == len(segments) - 1 else traverse
                next_fd = os.open(part, mode, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            yield fd
        finally:
            os.close(fd)

    def read(self, path: str) -> dict:
        parts = _parts(path)
        with self._directory(parts[:-1]) as parent:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                    raise ValueError("File is not a permitted regular text file.")
                with os.fdopen(os.dup(fd), "rb") as stream:
                    data = stream.read(MAX_BYTES + 1)
            finally:
                os.close(fd)
        return {"path": path, "sha256": digest(data), "text": _check_text(data)}

    def tree(self, max_depth: int = 3) -> dict:
        if type(max_depth) is not int or not 1 <= max_depth <= 5:
            raise ValueError("Tree depth must be between 1 and 5.")
        found = []
        visited = 0

        def walk(parts, depth):
            nonlocal visited
            with self._directory(parts) as fd:
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if visited >= MAX_ENTRIES:
                            break
                        visited += 1
                        name = entry.name
                        if not _safe_segment(name) or entry.is_symlink():
                            continue
                        path = "/".join((*parts, name))
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                found.append({"path": path, "type": "directory"})
                                if depth < max_depth:
                                    walk((*parts, name), depth + 1)
                            elif entry.is_file(follow_symlinks=False) and PurePosixPath(name).suffix.lower() in SUFFIXES:
                                info = entry.stat(follow_symlinks=False)
                                if info.st_nlink == 1 and info.st_size <= MAX_BYTES:
                                    found.append({"path": path, "type": "file"})
                        except (OSError, ValueError):
                            continue

        walk((), 1)
        return {"entries": sorted(found, key=lambda e: e["path"]), "truncated": visited >= MAX_ENTRIES}

    def search(self, literal: str) -> dict:
        if not isinstance(literal, str) or not 1 <= len(literal) <= 200 or "\n" in literal:
            raise ValueError("Use a single literal search term of 1-200 characters.")
        results = []
        for entry in self.tree(5)["entries"]:
            if entry["type"] != "file":
                continue
            try:
                text = self.read(entry["path"])["text"]
            except (OSError, ValueError, UnicodeError):
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if literal in line:
                    results.append({"path": entry["path"], "line": number, "text": line[:500]})
                    if len(results) >= 50:
                        return {"matches": results, "truncated": True}
        return {"matches": results, "truncated": False}

    def preview_write(self, path: str, text: str) -> dict:
        parts = _parts(path)
        data = text.encode("utf-8")
        _check_text(data)
        with self._directory(parts[:-1]):
            pass
        try:
            old = self.read(path)
        except FileNotFoundError:
            old = {"text": "", "sha256": None}
        diff = "".join(difflib.unified_diff(
            old["text"].splitlines(keepends=True), text.splitlines(keepends=True),
            fromfile="before/" + path, tofile="after/" + path,
        ))
        return {"path": path, "base_sha256": old["sha256"], "proposed_sha256": digest(data),
                "diff": diff[:16000], "truncated": len(diff) > 16000, "applied": False}

    def replace_owner_approved(
        self, path: str, text: str, base_sha256: str, approved_sha256: str
    ) -> dict:
        """Owner-local CLI only, for a quiescent workspace; never exposed to MCP.

        Require the exact reviewed old and proposed digests. Advisory locking
        coordinates cooperative writers; no POSIX rename is a cross-process
        compare-and-swap. The owner must stop other writers before invoking.
        """
        import fcntl
        import secrets

        parts = _parts(path)
        data = text.encode("utf-8")
        _check_text(data)
        if not re.fullmatch(r"[a-f0-9]{64}", base_sha256):
            raise ValueError("A reviewed base SHA-256 is required.")
        if digest(data) != approved_sha256:
            raise ValueError("Proposed content changed after owner review.")

        with self._directory(parts[:-1]) as parent:
            name = parts[-1]
            original = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            temporary = None
            try:
                fcntl.flock(original, fcntl.LOCK_EX | fcntl.LOCK_NB)
                before = os.fstat(original)
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_nlink != 1
                    or before.st_uid != os.geteuid()
                    or before.st_size > MAX_BYTES
                    or before.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX | 0o022)
                ):
                    raise ValueError("Target is not an owner-controlled regular text file.")

                def read_original():
                    os.lseek(original, 0, os.SEEK_SET)
                    with os.fdopen(os.dup(original), "rb") as stream:
                        return stream.read(MAX_BYTES + 1)

                def fingerprint(info):
                    return (
                        info.st_dev, info.st_ino, info.st_mode, info.st_uid,
                        info.st_gid, info.st_nlink, info.st_size,
                        info.st_mtime_ns, info.st_ctime_ns,
                    )

                old = read_original()
                _check_text(old)
                if digest(old) != base_sha256:
                    raise ValueError("Base changed after owner review; preview again.")
                if old == data:
                    return {"path": path, "sha256": base_sha256, "changed": False}

                candidate = ".nanou-edit-" + secrets.token_hex(16)
                fd = os.open(
                    candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600, dir_fd=parent,
                )
                temporary = candidate
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fchmod(stream.fileno(), stat.S_IMODE(before.st_mode))
                    os.fsync(stream.fileno())

                # Recheck identity, metadata and content immediately before
                # replacement. A non-cooperative concurrent writer is outside
                # the supported local-owner threat model.
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (
                    fingerprint(current) != fingerprint(before)
                    or fingerprint(os.fstat(original)) != fingerprint(before)
                    or digest(read_original()) != base_sha256
                    or fingerprint(os.fstat(original)) != fingerprint(before)
                    or fingerprint(os.stat(name, dir_fd=parent, follow_symlinks=False)) != fingerprint(before)
                ):
                    raise ValueError("Target changed during review; no replacement performed.")
                os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
                temporary = None
                os.fsync(parent)
                result = self.read(path)
                if result["sha256"] != approved_sha256:
                    raise RuntimeError("Post-write verification failed; inspect the local file.")
                return {"path": path, "sha256": result["sha256"], "changed": True}
            finally:
                if temporary is not None:
                    os.unlink(temporary, dir_fd=parent)
                os.close(original)

    def create_owner_approved(self, path: str, text: str, approved_sha256: str) -> dict:
        """Local operator CLI only. Atomically create a new file; never overwrite."""
        parts = _parts(path)
        data = text.encode("utf-8")
        _check_text(data)
        if digest(data) != approved_sha256:
            raise ValueError("Content changed after owner review.")
        if not hasattr(os, "link"):
            raise RuntimeError("Atomic new-file creation requires POSIX link support. Use Debian.")
        import secrets
        with self._directory(parts[:-1]) as parent:
            temporary = ".nanou-new-" + secrets.token_hex(16)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                # link() cannot replace an existing path (even a symlink).
                os.link(temporary, parts[-1], src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            finally:
                os.unlink(temporary, dir_fd=parent)
        return {"path": path, "sha256": digest(data), "created": True}
