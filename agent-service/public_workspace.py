"""Opt-in virtual workspace in the dedicated sandbox database, not host paths.

Only synthetic files. No host filesystem, shell, archive extraction, browser
file picker or arbitrary network access. A trusted human grants temporary
access to this entire small workspace, independently from the model's JWT.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import PurePosixPath
import re
import time
from uuid import uuid4

from commercial_store import SandboxLedger, _time
from public_runtime import PRINCIPAL
from tenant_policy import TenantContext

MAX_FILE = 256 * 1024
MAX_WRITE = 16 * 1024
MAX_TOTAL = 2 * 1024 * 1024
MAX_FILES = 32
GLOBAL_BYTES = 32 * 1024 * 1024
GLOBAL_FILES = 512
GRANT_SECONDS = 300
TEXT = frozenset({".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".jsx",
                  ".tsx", ".html", ".css", ".xml", ".yaml", ".yml", ".sql",
                  ".toml", ".kt", ".java", ".rs", ".go"})
BINARY = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".pptx"})
SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\Z")
SENSITIVE = re.compile(r"(?i)secret|credential|password|private[-_]?key|keystore|(^|[._-])env($|[._-])")
SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:github_pat_|gh[pousr]_|sk-(?:proj-|live-|test-)?|sb_secret_|AKIA)[A-Za-z0-9_-]{16,}|"
    r"(?i:\b(?:password|api[_-]?key|client[_-]?secret|access[_-]?token|refresh[_-]?token)"
    r"\s*[:=]\s*['\"])[^'\"\n]{12,}['\"]"
)
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS sandbox_workspace_files (
        owner_id TEXT NOT NULL REFERENCES accounts(account_id),
        path TEXT NOT NULL, revision TEXT NOT NULL, sha256 TEXT NOT NULL,
        content BYTEA NOT NULL CHECK(length(content)<=262144),
        PRIMARY KEY(owner_id,path))""",
    """CREATE TABLE IF NOT EXISTS sandbox_workspace_grants (
        owner_id TEXT PRIMARY KEY REFERENCES accounts(account_id),
        expires_at BIGINT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS sandbox_workspace_grant_epochs (
        owner_id TEXT PRIMARY KEY REFERENCES accounts(account_id),
        generation TEXT NOT NULL)""",
)
TOOLS = frozenset({"file_list", "file_info", "file_read", "file_create", "file_write",
                   "file_copy", "file_move", "file_search"})


def validate_path(path):
    if not isinstance(path, str) or not 1 <= len(path) <= 240:
        raise ValueError("Use a bounded relative workspace path.")
    parts = path.split("/")
    if len(parts) > 8 or any(not SEGMENT.fullmatch(p) or p.endswith(".")
                            or SENSITIVE.search(p) for p in parts):
        raise ValueError("Protected or invalid workspace path.")
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in TEXT | BINARY:
        raise ValueError("Unsupported file type.")
    return suffix


def text_content(data):
    text = data.decode("utf-8")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in text) or "\x7f" in text or SECRET_TEXT.search(text):
        raise ValueError("Protected or unsupported text content.")
    return text


def validate_bytes(path, data):
    suffix = validate_path(path)
    if not isinstance(data, bytes) or len(data) > MAX_FILE:
        raise ValueError("File exceeds sandbox byte limit.")
    if suffix in TEXT:
        text_content(data)
    return suffix


class SandboxWorkspace:
    def __init__(self, ledger):
        if not isinstance(ledger, SandboxLedger):
            raise TypeError("Dedicated sandbox ledger required.")
        self.ledger = ledger
        with ledger._transaction() as db:
            for statement in SCHEMA:
                db.execute(statement)

    @staticmethod
    def _human(ctx):
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise ValueError("Independent human authorization required.")
        return ctx.account

    @staticmethod
    def _meta(row):
        return {"path": row[0], "revision": row[1], "sha256": row[2],
                "size": row[3], "text": validate_path(row[0]) in TEXT}

    def _rows(self, db, owner):
        return db.execute("""SELECT path,revision,sha256,length(content)
                            FROM sandbox_workspace_files WHERE owner_id=?
                            ORDER BY path""", (owner,)).fetchall()

    def _file(self, db, owner, path):
        validate_path(path)
        row = db.execute("""SELECT path,revision,sha256,length(content),content
                            FROM sandbox_workspace_files WHERE owner_id=? AND path=?""",
                         (owner, path)).fetchone()
        if row is None:
            raise ValueError("File unavailable.")
        return row

    @staticmethod
    def _grant_active(db, owner):
        row = db.execute("SELECT expires_at FROM sandbox_workspace_grants WHERE owner_id=?",
                         (owner,)).fetchone()
        return row[0] if row and row[0] > int(time.time()) else 0

    @staticmethod
    def _grant_generation(db, owner):
        row = db.execute("SELECT generation FROM sandbox_workspace_grant_epochs WHERE owner_id=?",
                         (owner,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _revoke_grant(db, owner):
        db.execute("DELETE FROM sandbox_workspace_grants WHERE owner_id=?", (owner,))
        db.execute("DELETE FROM sandbox_workspace_grant_epochs WHERE owner_id=?", (owner,))

    def human_grant(self, ctx):
        owner = self._human(ctx)
        with self.ledger._transaction() as db:
            self.ledger._ensure_account(db, owner)
            expiry = int(time.time()) + GRANT_SECONDS
            db.execute("""INSERT INTO sandbox_workspace_grants(owner_id,expires_at) VALUES (?,?)
                       ON CONFLICT(owner_id) DO UPDATE SET expires_at=excluded.expires_at""",
                       (owner, expiry))
            db.execute("""INSERT INTO sandbox_workspace_grant_epochs(owner_id,generation) VALUES (?,?)
                       ON CONFLICT(owner_id) DO UPDATE SET generation=excluded.generation""",
                       (owner, str(uuid4())))
            return expiry

    def human_revoke(self, ctx):
        owner = self._human(ctx)
        with self.ledger._transaction() as db:
            self._revoke_grant(db, owner)

    def human_list(self, ctx):
        owner = self._human(ctx)
        with self.ledger._transaction() as db:
            return {"files": [self._meta(r) for r in self._rows(db, owner)],
                    "grant_expires_at": self._grant_active(db, owner)}

    def human_upload(self, ctx, path, data):
        owner = self._human(ctx)
        validate_bytes(path, data)
        with self.ledger._transaction() as db:
            # A newly uploaded file must not become model-visible through a
            # previously approved grant. Revoke before adding private data.
            self._revoke_grant(db, owner)
            return self._create(db, owner, path, data)

    def human_download(self, ctx, path):
        owner = self._human(ctx)
        with self.ledger._transaction() as db:
            row = self._file(db, owner, path)
            return self._meta(row), bytes(row[4])

    def human_remove(self, ctx, path, revision):
        owner = self._human(ctx)
        with self.ledger._transaction() as db:
            self._require_revision(self._file(db, owner, path), revision)
            db.execute("DELETE FROM sandbox_workspace_files WHERE owner_id=? AND path=?", (owner, path))
            self._revoke_grant(db, owner)

    @staticmethod
    def _require_revision(row, expected):
        if not isinstance(expected, str) or row[1] != expected:
            raise ValueError("File changed; reopen and review its revision.")

    def _check_capacity(self, db, owner, byte_delta, file_delta):
        for clause, params, max_bytes, max_files in (
            (" WHERE owner_id=?", (owner,), MAX_TOTAL, MAX_FILES),
            ("", (), GLOBAL_BYTES, GLOBAL_FILES),
        ):
            # Clause is chosen only from the two fixed SQL literals above.
            count, total = db.execute("SELECT count(*),coalesce(sum(length(content)),0) FROM sandbox_workspace_files" + clause,
                                      params).fetchone()
            if count + file_delta > max_files or total + byte_delta > max_bytes:
                raise ValueError("Workspace storage limit reached.")

    def _check_destination(self, db, owner, path, *, excluding=None):
        validate_path(path)
        for row in self._rows(db, owner):
            other = row[0]
            if other == excluding:
                continue
            if (other == path or other.startswith(path + "/") or path.startswith(other + "/")):
                raise ValueError("Destination already exists or conflicts with a directory.")

    def _create(self, db, owner, path, data):
        validate_bytes(path, data)
        self._check_destination(db, owner, path)
        self._check_capacity(db, owner, len(data), 1)
        self.ledger._ensure_account(db, owner)
        revision, digest = str(uuid4()), hashlib.sha256(data).hexdigest()
        db.execute("""INSERT INTO sandbox_workspace_files(owner_id,path,revision,sha256,content)
                       VALUES (?,?,?,?,?)""", (owner, path, revision, digest, data))
        return self._meta(self._file(db, owner, path))

    @staticmethod
    def _model_bytes(path, text):
        if validate_path(path) not in TEXT or not isinstance(text, str):
            raise ValueError("Model writes support text/code only.")
        data = text.encode("utf-8")
        if len(data) > MAX_WRITE:
            raise ValueError("Model write exceeds 16 KiB.")
        validate_bytes(path, data)
        return data

    def _operation(self, db, owner, name, args):
        if name == "file_list":
            return {"files": [self._meta(r) for r in self._rows(db, owner)]}
        if name == "file_search":
            query = args["query"]
            if not isinstance(query, str) or not 1 <= len(query) <= 200 or any(c in query for c in "\r\n"):
                raise ValueError("Use a bounded literal search.")
            found = []
            for item in self._rows(db, owner):
                if validate_path(item[0]) not in TEXT:
                    continue
                row = self._file(db, owner, item[0])
                for n, line in enumerate(text_content(bytes(row[4])).splitlines(), 1):
                    if query in line:
                        found.append({"path": row[0], "line": n, "text": line[:300]})
                        if len(found) == 20:
                            return {"matches": found, "truncated": True}
            return {"matches": found, "truncated": False}
        path = args["path"]
        if name == "file_create":
            return self._create(db, owner, path, self._model_bytes(path, args["text"]))
        row = self._file(db, owner, path)
        if name == "file_info":
            return self._meta(row)
        if name == "file_read":
            if validate_path(path) not in TEXT:
                raise ValueError("Binary file content is human-download only.")
            offset = args["offset"]
            text = text_content(bytes(row[4]))
            if type(offset) is not int or not 0 <= offset <= len(text):
                raise ValueError("Invalid character offset.")
            end = min(offset + 8000, len(text))
            return {**self._meta(row), "text": text[offset:end], "next_offset": end if end < len(text) else None}
        self._require_revision(row, args["revision"])
        if validate_path(path) not in TEXT:
            raise ValueError("Model mutations support text/code only.")
        if name == "file_write":
            data = self._model_bytes(path, args["text"])
            self._check_capacity(db, owner, len(data) - row[3], 0)
            db.execute("""UPDATE sandbox_workspace_files SET revision=?,sha256=?,content=?
                          WHERE owner_id=? AND path=?""",
                       (str(uuid4()), hashlib.sha256(data).hexdigest(), data, owner, path))
            return self._meta(self._file(db, owner, path))
        destination = args["destination"]
        if validate_path(destination) not in TEXT:
            raise ValueError("Model destinations support text/code only.")
        if name == "file_copy":
            return self._create(db, owner, destination, bytes(row[4]))
        if name == "file_move":
            if destination == path:
                raise ValueError("Choose a new destination.")
            self._check_destination(db, owner, destination, excluding=path)
            db.execute("UPDATE sandbox_workspace_files SET path=?,revision=? WHERE owner_id=? AND path=?",
                       (destination, str(uuid4()), owner, path))
            return self._meta(self._file(db, owner, destination))
        raise ValueError("Unknown workspace action.")

    def invoke(self, name, arguments):
        ctx = PRINCIPAL.get()
        if not isinstance(ctx, TenantContext) or name not in TOOLS:
            return {"error": "Workspace unavailable."}
        fields = {
            "file_list": set(), "file_info": {"path"}, "file_read": {"path", "offset"},
            "file_create": {"path", "text"}, "file_write": {"path", "revision", "text"},
            "file_copy": {"path", "revision", "destination"},
            "file_move": {"path", "revision", "destination"}, "file_search": {"query"},
        }
        if not isinstance(arguments, dict) or set(arguments) != fields[name]:
            return {"error": "Invalid workspace arguments."}
        try:
            with self.ledger._transaction() as db:
                if not self._grant_active(db, ctx.account):
                    return {"error": "Independent human workspace grant required."}
                stamp, month = _time(datetime.now(timezone.utc))
                if not self.ledger._consume_in_transaction(db, ctx.account, stamp, month)["allowed"]:
                    return {"error": "Monthly quota exhausted."}
                # Grant check, quota reservation and mutation share one transaction.
                # A rejected operation rolls back its credit as well.
                return self._operation(db, ctx.account, name, arguments)
        except (ValueError, UnicodeError, TypeError):
            return {"error": "Workspace operation rejected. Check path, type, revision or storage limits."}
        except Exception:
            return {"error": "Workspace unavailable."}
