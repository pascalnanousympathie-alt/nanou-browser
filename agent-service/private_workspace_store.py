"""Dedicated encrypted private workspace snapshot, never the payment DB.

Production-facing constructor enforces dedicated DSN, verified TLS and a
restricted runtime role. SQL migration is executed separately by the schema
owner. No DDL, plaintext database storage, or memory fallback at runtime.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from uuid import UUID

import psycopg
from psycopg.conninfo import conninfo_to_dict
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from private_workspace import PrivateWorkspace, MAX_FILES, MAX_FILE, MAX_TOTAL, _path, text_content

DATABASE = "nanou_browser_private_workspace"
ROLE = "nanou_workspace_runtime"
TABLE = "nanou_private_workspace.snapshot"
AAD = b"nanou-private-workspace:snapshot:v1"
MAX_SEALED = 1024 * 1024
WRITE_TOOLS = frozenset({"file_create", "file_write", "file_copy", "file_move", "file_append", "file_replace"})


def parse_key(value):
    if not isinstance(value, str) or len(value) != 44:
        raise ValueError("Dedicated workspace encryption key required.")
    try:
        raw = base64.b64decode(value, altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Invalid workspace encryption key.") from None
    if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode("ascii") != value:
        raise ValueError("Invalid workspace encryption key.")
    return raw


def validate_dsn(dsn):
    try:
        if not isinstance(dsn, str) or len(dsn) > 4096 or not dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError
        cfg = conninfo_to_dict(dsn)
        allowed = {"host", "port", "user", "password", "dbname", "sslmode", "sslrootcert",
                   "channel_binding", "connect_timeout"}
        host = cfg.get("host", "")
        if (set(cfg) - allowed or cfg.get("dbname") != DATABASE or cfg.get("user") != ROLE
                or cfg.get("sslmode") != "verify-full" or not host
                or any(c.isspace() or c in ",/" for c in host) or not cfg.get("password")):
            raise ValueError
    except (ValueError, TypeError, psycopg.Error):
        raise ValueError("Dedicated workspace PostgreSQL URL with verified TLS required.") from None
    return dsn


def seal(workspace, key):
    rows = [{"path": path, "revision": row[0], "sha256": row[1],
             "data": base64.b64encode(row[2]).decode("ascii")}
            for path, row in sorted(workspace._files.items())]
    raw = json.dumps({"version": 1, "files": rows}, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    nonce = os.urandom(12)
    blob = nonce + AESGCM(key).encrypt(nonce, raw, AAD)
    if len(blob) > MAX_SEALED:
        raise ValueError("Encrypted workspace exceeds its limit.")
    return blob


def reopen(blob, key):
    store = PrivateWorkspace()
    if blob is None:
        return store
    if not isinstance(blob, (bytes, bytearray, memoryview)) or not 28 <= len(blob) <= MAX_SEALED:
        raise ValueError("Invalid encrypted workspace snapshot.")
    blob = bytes(blob)
    payload = json.loads(AESGCM(key).decrypt(blob[:12], blob[12:], AAD))
    if not isinstance(payload, dict) or set(payload) != {"version", "files"} or type(payload["version"]) is not int or payload["version"] != 1:
        raise ValueError("Invalid workspace snapshot version.")
    rows = payload["files"]
    if not isinstance(rows, list) or len(rows) > MAX_FILES:
        raise ValueError("Invalid workspace snapshot files.")
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "revision", "sha256", "data"}:
            raise ValueError("Invalid workspace record.")
        path = _path(row["path"])
        revision, digest = row["revision"], row["sha256"]
        if not isinstance(revision, str) or str(UUID(revision)) != revision:
            raise ValueError("Invalid workspace revision.")
        encoded = row["data"]
        if not isinstance(encoded, str) or len(encoded) > ((MAX_FILE + 2) // 3) * 4:
            raise ValueError("Invalid workspace file size.")
        data = base64.b64decode(encoded, validate=True)
        if len(data) > MAX_FILE or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Invalid workspace digest.")
        text_content(data)
        store._destination(path)
        store._capacity(len(data), 1)
        store._files[path] = (revision, digest, data)
    return store


class PostgresWorkspaceStore:
    def __init__(self, dsn, key):
        self.dsn = validate_dsn(dsn)
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError("Invalid workspace key.")
        self.key = key

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get("NANOU_PRIVATE_WORKSPACE_DATABASE_URL", ""),
                   parse_key(os.environ.get("NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY", "")))

    @staticmethod
    def verify_connection(connection):
        if not connection.pgconn.ssl_in_use:
            raise ValueError("Verified TLS required.")
        PostgresWorkspaceStore.verify_identity(connection)

    @staticmethod
    def verify_identity(connection):
        row = connection.execute(
            """SELECT current_database(), current_user, rolsuper, rolcreatedb, rolcreaterole,
                      rolbypassrls, rolreplication,
                      has_schema_privilege(current_user, 'nanou_private_workspace', 'CREATE'),
                      has_table_privilege(current_user, 'nanou_private_workspace.snapshot', 'SELECT'),
                      has_column_privilege(current_user, 'nanou_private_workspace.snapshot', 'sealed', 'UPDATE'),
                      has_column_privilege(current_user, 'nanou_private_workspace.snapshot', 'id', 'UPDATE'),
                      has_table_privilege(current_user, 'nanou_private_workspace.snapshot', 'INSERT'),
                      has_table_privilege(current_user, 'nanou_private_workspace.snapshot', 'DELETE'),
                      has_table_privilege(current_user, 'nanou_private_workspace.snapshot', 'TRUNCATE')
               FROM pg_roles WHERE rolname=current_user"""
        ).fetchone()
        if row != (DATABASE, ROLE, False, False, False, False, False, False,
                   True, True, False, False, False, False):
            raise ValueError("Dedicated restricted workspace runtime role required.")

    @staticmethod
    def operate_connection(connection, key, name, arguments):
        """Internal atomic storage operation; caller owns transaction and validation.

        The hosted integration test uses a private local Unix socket, never a
        production TLS bypass. Only invoke() is exposed through the MCP path.
        """
        connection.execute("SET LOCAL lock_timeout = '3s'")
        connection.execute("SET LOCAL statement_timeout = '8s'")
        row = connection.execute("SELECT sealed FROM nanou_private_workspace.snapshot WHERE id=1 FOR UPDATE").fetchone()
        if row is None:
            raise ValueError("Workspace migration required.")
        workspace = reopen(row[0], key)
        result = workspace._operate(name, arguments)
        if name in WRITE_TOOLS:
            blob = seal(workspace, key)
            changed = connection.execute("UPDATE nanou_private_workspace.snapshot SET sealed=%s WHERE id=1", (blob,))
            if changed.rowcount != 1:
                raise ValueError("Workspace update conflict.")
        if name == "file_list":
            result["storage"] = "encrypted_postgres"
        return result

    def invoke(self, name, arguments):
        try:
            with psycopg.connect(self.dsn, connect_timeout=8, application_name="nanou-private-workspace") as connection:
                self.verify_connection(connection)
                return self.operate_connection(connection, self.key, name, arguments)
        except (psycopg.Error, InvalidTag, ValueError, TypeError, UnicodeError, KeyError, OverflowError):
            # Never disclose DSN, encryption material, ciphertext or raw database errors.
            return {"error": "Encrypted workspace unavailable or operation rejected; no volatile fallback."}
