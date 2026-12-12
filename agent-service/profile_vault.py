"""Owner-local encrypted browser profile storage foundation.

Only call save_approved/load_approved from a separately verified owner
approval boundary. Never register them as browser MCP tools or expose
the returned storage state to the model. This is not a cloud persistence
adapter: Render Free's filesystem is not durable.
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_STATE = 256 * 1024
MAX_TTL = 7 * 24 * 60 * 60
MAX_PROFILES = 10
COOKIE_FIELDS = {"name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite"}


def _origin(value: str) -> str:
    if not isinstance(value, str) or not value.isascii() or len(value) > 300:
        raise ValueError("A fixed public HTTPS origin is required.")
    p = urlsplit(value)
    host = p.hostname or ""
    if (p.scheme != "https" or p.username or p.password or p.query or p.fragment
            or p.path not in ("", "/") or p.port not in (None, 443)
            or "." not in host or host.endswith((".local", ".localhost"))
            or not re.fullmatch(r"[a-z0-9.-]+", host)):
        raise ValueError("A fixed public HTTPS origin is required.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP origins are not supported by the profile vault.")
    return "https://" + host


def _owner(value: str) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 512
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("An owner identifier is required.")
    return value


def _profile(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid profile identifier.") from None


def _text(value, limit):
    return isinstance(value, str) and len(value.encode("utf-8")) <= limit and "\x00" not in value


def _serialize_state(state: dict, origin: str) -> bytes:
    """Reject, rather than silently broaden, the initial exact-origin policy."""
    if not isinstance(state, dict) or set(state) != {"cookies", "origins"}:
        raise ValueError("Unsupported browser storage state.")
    cookies, origins = state["cookies"], state["origins"]
    host = urlsplit(origin).hostname
    if not isinstance(cookies, list) or len(cookies) > 100 or not isinstance(origins, list) or len(origins) > 1:
        raise ValueError("Browser state exceeds permitted limits.")
    for cookie in cookies:
        if (
            not isinstance(cookie, dict) or set(cookie) != COOKIE_FIELDS
            or cookie["domain"] != host or cookie["secure"] is not True
            or type(cookie["httpOnly"]) is not bool
            or not _text(cookie["name"], 256) or not _text(cookie["value"], 8192)
            or not _text(cookie["path"], 1024) or not cookie["path"].startswith("/")
            or type(cookie["expires"]) not in (int, float) or not math.isfinite(cookie["expires"])
            or cookie["sameSite"] not in ("Strict", "Lax", "None")
        ):
            raise ValueError("Cookie is not permitted for this exact HTTPS origin.")
    for item in origins:
        if not isinstance(item, dict) or set(item) != {"origin", "localStorage"} or item["origin"] != origin:
            raise ValueError("Cross-origin or unsupported storage is not permitted.")
        entries = item["localStorage"]
        if not isinstance(entries, list) or len(entries) > 100:
            raise ValueError("Too many local storage entries.")
        for entry in entries:
            if (not isinstance(entry, dict) or set(entry) != {"name", "value"}
                    or not _text(entry["name"], 1024) or not _text(entry["value"], 16384)):
                raise ValueError("Unsupported local storage entry.")
    data = json.dumps(state, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_STATE:
        raise ValueError("Browser state exceeds encrypted storage limit.")
    return data


class LocalProfileVault:
    """Explicit owner-local SQLite store; all browser-state bytes are AES-GCM encrypted."""

    def __init__(self, db_path: str | Path, key: bytes, key_id: str):
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
            raise RuntimeError("This local vault requires POSIX private-file support.")
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError("A host-managed 32-byte AES key is required.")
        if not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key_id):
            raise ValueError("A valid encryption-key identifier is required.")
        path = Path(db_path)
        if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
            raise ValueError("Use a canonical absolute path in a private owner directory.")
        directory = path.parent.stat()
        if directory.st_uid != os.getuid() or stat.S_IMODE(directory.st_mode) & 0o077:
            raise ValueError("Vault parent directory must be owner-only (0700).")
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        self.path = path
        self.key_id = key_id
        self._cipher = AESGCM(key)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS profiles (
                owner_id TEXT NOT NULL,
                profile_id TEXT NOT NULL,
                origin TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                key_id TEXT NOT NULL,
                nonce BLOB NOT NULL,
                ciphertext BLOB NOT NULL,
                PRIMARY KEY(owner_id, profile_id)
            )""")

    @contextmanager
    def _connect(self):
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("Vault file is not a private regular file.")
        db = sqlite3.connect(self.path, timeout=3)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _aad(owner, profile, origin, expiry, key_id) -> bytes:
        return json.dumps(["nanou-profile-v1", owner, profile, origin, expiry, key_id],
                          ensure_ascii=True, separators=(",", ":")).encode("utf-8")

    def save_approved(self, owner_id: str, origin: str, state: dict, ttl_seconds: int = 86400) -> dict:
        owner, origin = _owner(owner_id), _origin(origin)
        if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= MAX_TTL:
            raise ValueError("Profile TTL must be between 60 seconds and seven days.")
        data = _serialize_state(state, origin)
        now = int(time.time())
        expiry = now + ttl_seconds
        profile = str(uuid4())
        nonce = os.urandom(12)
        encrypted = self._cipher.encrypt(nonce, data, self._aad(owner, profile, origin, expiry, self.key_id))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM profiles WHERE owner_id = ? AND expires_at <= ?", (owner, now))
            count = db.execute("SELECT COUNT(*) FROM profiles WHERE owner_id = ?", (owner,)).fetchone()[0]
            if count >= MAX_PROFILES:
                raise ValueError("Owner profile limit reached; revoke an existing profile.")
            db.execute("INSERT INTO profiles VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (owner, profile, origin, expiry, self.key_id, nonce, encrypted))
        return {"profile_id": profile, "origin": origin, "expires_at": expiry}

    def load_approved(self, owner_id: str, profile_id: str, origin: str) -> dict:
        owner, profile, origin = _owner(owner_id), _profile(profile_id), _origin(origin)
        with self._connect() as db:
            row = db.execute(
                "SELECT origin, expires_at, key_id, nonce, ciphertext FROM profiles "
                "WHERE owner_id = ? AND profile_id = ?", (owner, profile)
            ).fetchone()
        if not row or row[0] != origin or row[1] <= int(time.time()) or row[2] != self.key_id:
            raise ValueError("Profile is unavailable for this owner and origin.")
        stored_origin, expiry, key_id, nonce, ciphertext = row
        try:
            plaintext = self._cipher.decrypt(nonce, ciphertext,
                                             self._aad(owner, profile, stored_origin, expiry, key_id))
            state = json.loads(plaintext)
            _serialize_state(state, origin)
            return state  # Internal browser context input only, NEVER a tool result.
        except (InvalidTag, ValueError, TypeError, UnicodeError):
            raise ValueError("Profile cannot be restored.") from None

    def list_metadata(self, owner_id: str) -> list[dict]:
        owner = _owner(owner_id)
        with self._connect() as db:
            rows = db.execute(
                "SELECT profile_id, origin, expires_at FROM profiles WHERE owner_id = ? "
                "AND expires_at > ? ORDER BY expires_at LIMIT ?", (owner, int(time.time()), MAX_PROFILES)
            ).fetchall()
        return [{"profile_id": profile, "origin": origin, "expires_at": expiry}
                for profile, origin, expiry in rows]

    def revoke(self, owner_id: str, profile_id: str) -> bool:
        owner, profile = _owner(owner_id), _profile(profile_id)
        with self._connect() as db:
            result = db.execute("DELETE FROM profiles WHERE owner_id = ? AND profile_id = ?", (owner, profile))
            return result.rowcount == 1
