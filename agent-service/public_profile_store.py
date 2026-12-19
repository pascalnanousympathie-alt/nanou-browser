"""Internal encrypted profile storage for isolated synthetic sandbox tests.

Never register these methods as MCP tools or serialize decrypted state in
HTTP responses. An independently verified human-consent boundary must
authorize each save/restore. No actual browser capture/restore is enabled.
"""
from __future__ import annotations

import json
import os
import re
import time
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from commercial_store import SandboxLedger
from profile_vault import MAX_STATE, MAX_TTL, MAX_PROFILES, _origin, _serialize_state
from tenant_policy import TenantContext, _resource
from profile_consent import ProfileConsentRegistry
from public_runtime import PRINCIPAL


SCHEMA = """
CREATE TABLE IF NOT EXISTS sandbox_encrypted_profiles (
    owner_id TEXT NOT NULL REFERENCES accounts(account_id),
    profile_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    key_id TEXT NOT NULL,
    nonce BYTEA NOT NULL CHECK (length(nonce) = 12),
    ciphertext BYTEA NOT NULL CHECK (length(ciphertext) BETWEEN 16 AND 262160),
    PRIMARY KEY(owner_id,profile_id)
)
"""


class SandboxProfileStore:
    def __init__(self, ledger: SandboxLedger, *, keys: dict[str, bytes],
                 active_key: str, test_origins: frozenset[str], consent: ProfileConsentRegistry,
                 initialize: bool = True):
        if not isinstance(ledger, SandboxLedger):
            raise TypeError("A dedicated sandbox ledger is required.")
        if not isinstance(keys, dict) or not 1 <= len(keys) <= 4:
            raise ValueError("Provide a bounded host-managed keyring.")
        if any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k)
               or not isinstance(v, bytes) or len(v) != 32 for k, v in keys.items()):
            raise ValueError("Invalid host-managed profile keyring.")
        if not isinstance(active_key, str) or active_key not in keys:
            raise ValueError("An active encryption key is required.")
        if (not isinstance(test_origins, frozenset) or not 1 <= len(test_origins) <= 8
                or any(_origin(x) != x for x in test_origins)):
            raise ValueError("A bounded exact HTTPS test-origin allowlist is required.")
        if not isinstance(consent, ProfileConsentRegistry):
            raise TypeError("A separate consent registry is required.")
        self.ledger = ledger
        self.consent = consent
        self.active_key = active_key
        self.test_origins = test_origins
        self._ciphers = {key_id: AESGCM(key) for key_id, key in keys.items()}
        if type(initialize) is not bool:
            raise ValueError("Explicit schema initialization mode required.")
        with ledger._transaction() as db:
            if initialize:
                db.execute(SCHEMA)
            else:
                # The hosted test role can use only pre-provisioned tables.
                db.execute("SELECT owner_id,profile_id,origin,expires_at,key_id,nonce,ciphertext "
                           "FROM sandbox_encrypted_profiles LIMIT 0")

    @staticmethod
    def _owner(ctx):
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise ValueError("A verified tenant context is required.")
        return ctx.account

    def _approved_origin(self, origin):
        origin = _origin(origin)
        if origin not in self.test_origins:
            raise ValueError("Profile origin is outside the sandbox allowlist.")
        return origin

    @staticmethod
    def _aad(owner, profile, origin, expiry, key_id):
        return json.dumps(["nanou-public-sandbox-profile-v1", owner, profile, origin,
                           expiry, key_id], separators=(",", ":")).encode("utf-8")

    def _seal(self, owner, profile, origin, expiry, data):
        key_id = self.active_key
        nonce = os.urandom(12)
        ciphertext = self._ciphers[key_id].encrypt(
            nonce, data, self._aad(owner, profile, origin, expiry, key_id))
        return key_id, nonce, ciphertext

    def _open(self, owner, profile, row):
        origin, expiry, key_id, nonce, ciphertext = row
        if (key_id not in self._ciphers or origin not in self.test_origins
                or len(nonce) != 12 or not 16 <= len(ciphertext) <= MAX_STATE + 16):
            raise ValueError("Profile unavailable.")
        try:
            data = self._ciphers[key_id].decrypt(
                bytes(nonce), bytes(ciphertext), self._aad(owner, profile, origin, expiry, key_id))
            state = json.loads(data)
            _serialize_state(state, origin)
            return state
        except (InvalidTag, ValueError, TypeError, UnicodeError, RecursionError):
            raise ValueError("Profile unavailable.") from None

    def save_approved(self, ctx: TenantContext, origin: str, state: dict,
                      *, session_id: str, permit_id: str, ttl_seconds: int = 86400):
        """Trusted human-side caller only. Return metadata, never storage state."""
        owner, origin = self._owner(ctx), self._approved_origin(origin)
        if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= MAX_TTL:
            raise ValueError("Profile TTL must be 60 seconds to seven days.")
        self.consent.consume(ctx, "save", origin, session_id, permit_id)
        data = _serialize_state(state, origin)
        now = int(time.time())
        expiry, profile = now + ttl_seconds, str(uuid4())
        key_id, nonce, ciphertext = self._seal(owner, profile, origin, expiry, data)
        with self.ledger._transaction() as db:
            self.ledger._ensure_account(db, owner)
            db.execute("DELETE FROM sandbox_encrypted_profiles WHERE owner_id=? AND expires_at<=?",
                       (owner, now))
            count = db.execute("SELECT count(*) FROM sandbox_encrypted_profiles WHERE owner_id=?",
                               (owner,)).fetchone()[0]
            if count >= MAX_PROFILES:
                raise ValueError("Profile limit reached.")
            db.execute("""INSERT INTO sandbox_encrypted_profiles
                        (owner_id,profile_id,origin,expires_at,key_id,nonce,ciphertext)
                        VALUES (?,?,?,?,?,?,?)""",
                       (owner, profile, origin, expiry, key_id, nonce, ciphertext))
        return {"profile_id": profile, "origin": origin, "expires_at": expiry}

    def load_approved(self, ctx: TenantContext, profile_id: str, origin: str, *, permit_id: str):
        """Internal context input only, after independent human consent."""
        owner, profile = self._owner(ctx), _resource(profile_id)
        origin = self._approved_origin(origin)
        self.consent.consume(ctx, "restore", origin, profile, permit_id)
        with self.ledger._transaction() as db:
            row = db.execute("""SELECT origin,expires_at,key_id,nonce,ciphertext
                                FROM sandbox_encrypted_profiles
                                WHERE owner_id=? AND profile_id=?""", (owner, profile)).fetchone()
            if not row or row[0] != origin or row[1] <= int(time.time()):
                raise ValueError("Profile unavailable.")
            state = self._open(owner, profile, row)
            # Lazy re-encryption after explicitly approved access; never
            # extend the lifetime or change the owner or origin.
            if row[2] != self.active_key:
                key_id, nonce, ciphertext = self._seal(
                    owner, profile, origin, row[1], _serialize_state(state, origin))
                db.execute("""UPDATE sandbox_encrypted_profiles
                              SET key_id=?,nonce=?,ciphertext=?
                              WHERE owner_id=? AND profile_id=?""",
                           (key_id, nonce, ciphertext, owner, profile))
            return state

    def list_metadata(self, ctx: TenantContext):
        owner = self._owner(ctx)
        with self.ledger._connection() as db:
            rows = db.execute("""SELECT profile_id,origin,expires_at FROM sandbox_encrypted_profiles
                                 WHERE owner_id=? AND expires_at>? ORDER BY expires_at,profile_id
                                 LIMIT ?""", (owner, int(time.time()), MAX_PROFILES)).fetchall()
        return [{"profile_id": row[0], "origin": row[1], "expires_at": row[2]}
                for row in rows if row[1] in self.test_origins]

    def revoke(self, ctx: TenantContext, profile_id: str):
        owner, profile = self._owner(ctx), _resource(profile_id)
        with self.ledger._transaction() as db:
            return db.execute("DELETE FROM sandbox_encrypted_profiles WHERE owner_id=? AND profile_id=?",
                              (owner, profile)).rowcount == 1

    def prune_expired(self):
        """Internal maintenance only; never expose this across tenants as a tool."""
        if PRINCIPAL.get() is not None:
            raise ValueError("Internal maintenance required.")
        with self.ledger._transaction() as db:
            return db.execute("DELETE FROM sandbox_encrypted_profiles WHERE expires_at<=?",
                              (int(time.time()),)).rowcount
