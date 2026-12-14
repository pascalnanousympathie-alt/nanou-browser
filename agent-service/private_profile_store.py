"""Owner-approved, exact-origin encrypted browser profile in a dedicated database.

One revision-guarded slot; raw state is internal to the browser restore path,
never an MCP tool or HTTP result. No volatile fallback.
"""
from __future__ import annotations

import base64
import json
import os
import time
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from profile_vault import _owner, _origin, _profile, _serialize_state, MAX_STATE, MAX_TTL

DATABASE = "nanou_browser_private_profiles"
ROLE = "nanou_profile_runtime"
MAX_SEALED = MAX_STATE + 4096


def parse_key(value):
    try:
        if not isinstance(value, str) or len(value) != 44:
            raise ValueError
        key = base64.b64decode(value, altchars=b"-_", validate=True)
        if len(key) != 32 or base64.urlsafe_b64encode(key).decode("ascii") != value:
            raise ValueError
        return key
    except (ValueError, TypeError):
        raise ValueError("Dedicated profile encryption key required.") from None


def validate_dsn(dsn):
    try:
        if not isinstance(dsn, str) or len(dsn) > 4096 or not dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError
        cfg = conninfo_to_dict(dsn)
        allowed = {"host", "port", "user", "password", "dbname", "sslmode",
                   "sslrootcert", "channel_binding", "connect_timeout"}
        host = cfg.get("host", "")
        if (set(cfg) - allowed or cfg.get("dbname") != DATABASE or cfg.get("user") != ROLE
                or cfg.get("sslmode") != "verify-full" or not host
                or any(c.isspace() or c in ",/" for c in host) or not cfg.get("password")):
            raise ValueError
    except (ValueError, TypeError, psycopg.Error):
        raise ValueError("Dedicated profile PostgreSQL URL with verified TLS required.") from None
    return dsn


def _aad(owner, origin):
    return json.dumps(["nanou-private-profile:v1", _owner(owner), _origin(origin)],
                      separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _metadata(record):
    return {"profile_id": record["profile_id"], "origin": record["origin"],
            "expires_at": record["expires_at"], "available": record["expires_at"] > int(time.time())}


def _seal(record, key, owner, origin):
    state = json.loads(_serialize_state(record["state"], origin))
    if record["origin"] != _origin(origin) or _profile(record["profile_id"]) != record["profile_id"]:
        raise ValueError("Invalid profile metadata.")
    expiry = record["expires_at"]
    if type(expiry) is not int or not 0 < expiry <= int(time.time()) + MAX_TTL:
        raise ValueError("Invalid profile expiry.")
    raw = json.dumps({"version": 1, "profile_id": record["profile_id"], "origin": origin,
                      "expires_at": expiry, "state": state}, ensure_ascii=True,
                     separators=(",", ":"), allow_nan=False).encode("ascii")
    nonce = os.urandom(12)
    sealed = nonce + AESGCM(key).encrypt(nonce, raw, _aad(owner, origin))
    if len(sealed) > MAX_SEALED:
        raise ValueError("Encrypted profile exceeds its limit.")
    return sealed


def _open(blob, key, owner, origin):
    if blob is None:
        return None
    if not isinstance(blob, (bytes, bytearray, memoryview)) or not 28 <= len(blob) <= MAX_SEALED:
        raise ValueError("Invalid encrypted profile.")
    blob = bytes(blob)
    record = json.loads(AESGCM(key).decrypt(blob[:12], blob[12:], _aad(owner, origin)))
    if (not isinstance(record, dict) or set(record) != {"version", "profile_id", "origin", "expires_at", "state"}
            or type(record["version"]) is not int or record["version"] != 1
            or record["origin"] != origin or _profile(record["profile_id"]) != record["profile_id"]
            or type(record["expires_at"]) is not int or record["expires_at"] <= 0):
        raise ValueError("Invalid encrypted profile metadata.")
    _serialize_state(record["state"], origin)
    return record


class PostgresProfileStore:
    def __init__(self, dsn, key, owner, origin):
        self.dsn = validate_dsn(dsn)
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError("Invalid profile key.")
        self.key, self.owner, self.origin = key, _owner(owner), _origin(origin)

    @classmethod
    def from_environment(cls):
        if os.environ.get("NANOU_PRIVATE_PROFILE_ENABLED") != "true":
            return None
        return cls(os.environ.get("NANOU_PRIVATE_PROFILE_DATABASE_URL", ""),
                   parse_key(os.environ.get("NANOU_PRIVATE_PROFILE_ENCRYPTION_KEY", "")),
                   os.environ.get("NANOU_PRIVATE_PROFILE_OWNER_ID", ""),
                   os.environ.get("NANOU_PRIVATE_PROFILE_ORIGIN", ""))

    @staticmethod
    def verify_identity(connection):
        row = connection.execute(
            """SELECT current_database(), current_user, rolsuper, rolcreatedb, rolcreaterole,
                      rolbypassrls, rolreplication,
                      has_schema_privilege(current_user, 'nanou_private_profiles', 'CREATE'),
                      has_table_privilege(current_user, 'nanou_private_profiles.snapshot', 'SELECT'),
                      has_column_privilege(current_user, 'nanou_private_profiles.snapshot', 'sealed', 'UPDATE'),
                      has_column_privilege(current_user, 'nanou_private_profiles.snapshot', 'id', 'UPDATE'),
                      has_table_privilege(current_user, 'nanou_private_profiles.snapshot', 'INSERT'),
                      has_table_privilege(current_user, 'nanou_private_profiles.snapshot', 'DELETE'),
                      has_table_privilege(current_user, 'nanou_private_profiles.snapshot', 'TRUNCATE')
               FROM pg_roles WHERE rolname=current_user""").fetchone()
        if row != (DATABASE, ROLE, False, False, False, False, False, False,
                   True, True, False, False, False, False):
            raise ValueError("Restricted profile runtime role required.")

    @staticmethod
    def operate_connection(connection, key, owner, origin, operation, arguments):
        """Caller owns transaction; local socket only in isolated CI."""
        connection.execute("SET LOCAL lock_timeout = '3s'")
        connection.execute("SET LOCAL statement_timeout = '8s'")
        row = connection.execute("SELECT sealed FROM nanou_private_profiles.snapshot WHERE id=1 FOR UPDATE").fetchone()
        if row is None:
            raise ValueError("Profile migration required.")
        current = _open(row[0], key, owner, origin)
        if operation == "status":
            return {"profile": _metadata(current) if current else None}
        if operation == "load":
            if not current or current["profile_id"] != _profile(arguments["profile_id"]) or not _metadata(current)["available"]:
                raise ValueError("Profile unavailable.")
            return current["state"]
        if operation == "save":
            expected = arguments["expected_profile_id"]
            if expected is not None:
                expected = _profile(expected)
            if expected != (current["profile_id"] if current else None):
                raise ValueError("Profile revision conflict.")
            ttl = arguments.get("ttl_seconds", 86400)
            if type(ttl) is not int or not 60 <= ttl <= MAX_TTL:
                raise ValueError("Invalid profile lifetime.")
            record = {"profile_id": str(uuid4()), "origin": origin,
                      "expires_at": int(time.time()) + ttl, "state": arguments["state"]}
            sealed, result = _seal(record, key, owner, origin), {"profile": _metadata(record)}
        elif operation == "revoke":
            if not current or current["profile_id"] != _profile(arguments["profile_id"]):
                raise ValueError("Profile revision conflict.")
            sealed, result = None, {"revoked": True}
        else:
            raise ValueError("Unknown profile operation.")
        changed = connection.execute("UPDATE nanou_private_profiles.snapshot SET sealed=%s WHERE id=1", (sealed,))
        if changed.rowcount != 1:
            raise ValueError("Profile update conflict.")
        return result

    def invoke(self, operation, arguments):
        with psycopg.connect(self.dsn, connect_timeout=8, application_name="nanou-private-profile") as connection:
            if not connection.pgconn.ssl_in_use:
                raise ValueError("Verified TLS required.")
            self.verify_identity(connection)
            return self.operate_connection(connection, self.key, self.owner, self.origin, operation, arguments)
