"""Synthetic state only; never capture real browser cookies in tests."""
import copy
import os
import sqlite3

import pytest

import profile_vault as pv


@pytest.fixture
def setup(tmp_path):
    private = tmp_path / "vault"
    private.mkdir(mode=0o700)
    db = private / "profiles.sqlite3"
    key = os.urandom(32)
    vault = pv.LocalProfileVault(db.resolve(), key, "test-v1")
    state = {
        "cookies": [{
            "name": "demo_session",
            "value": "synthetic-state-not-a-real-login-12345",
            "domain": "example.org",
            "path": "/",
            "expires": -1,
            "httpOnly": True,
            "secure": True,
            "sameSite": "Lax",
        }],
        "origins": [{"origin": "https://example.org",
                     "localStorage": [{"name": "demo", "value": "synthetic-local-storage-67890"}]}],
    }
    return db, key, vault, state


def test_encrypted_state_survives_reopen_without_plaintext(setup):
    db, key, vault, state = setup
    record = vault.save_approved("owner-A", "https://example.org", state)
    assert set(record) == {"profile_id", "origin", "expires_at"}
    persisted = db.read_bytes()
    assert b"synthetic-state-not-a-real-login-12345" not in persisted
    assert b"synthetic-local-storage-67890" not in persisted
    reopened = pv.LocalProfileVault(db.resolve(), key, "test-v1")
    assert reopened.load_approved("owner-A", record["profile_id"], record["origin"]) == state
    assert reopened.list_metadata("owner-A") == [record]
    assert reopened.list_metadata("owner-B") == []


def test_wrong_owner_origin_key_and_revocation(setup):
    db, key, vault, state = setup
    record = vault.save_approved("owner-A", "https://example.org", state)
    profile = record["profile_id"]
    with pytest.raises(ValueError):
        vault.load_approved("owner-B", profile, "https://example.org")
    with pytest.raises(ValueError):
        vault.load_approved("owner-A", profile, "https://elsewhere.org")
    wrong = pv.LocalProfileVault(db.resolve(), os.urandom(32), "test-v1")
    with pytest.raises(ValueError):
        wrong.load_approved("owner-A", profile, "https://example.org")
    assert not vault.revoke("owner-B", profile)
    assert vault.revoke("owner-A", profile)
    with pytest.raises(ValueError):
        vault.load_approved("owner-A", profile, "https://example.org")


@pytest.mark.parametrize("change", ["cross_origin", "domain_cookie", "insecure", "indexed_db"])
def test_rejects_broader_or_insecure_state(setup, change):
    _, _, vault, state = setup
    invalid = copy.deepcopy(state)
    if change == "cross_origin":
        invalid["origins"][0]["origin"] = "https://elsewhere.org"
    elif change == "domain_cookie":
        invalid["cookies"][0]["domain"] = ".example.org"
    elif change == "insecure":
        invalid["cookies"][0]["secure"] = False
    else:
        invalid["origins"][0]["indexedDB"] = []
    with pytest.raises(ValueError):
        vault.save_approved("owner-A", "https://example.org", invalid)


def test_expiry_and_ciphertext_tampering(setup, monkeypatch):
    db, _, vault, state = setup
    now = 1800000000
    monkeypatch.setattr(pv.time, "time", lambda: now)
    record = vault.save_approved("owner-A", "https://example.org", state, ttl_seconds=60)
    profile = record["profile_id"]
    monkeypatch.setattr(pv.time, "time", lambda: now + 61)
    assert vault.list_metadata("owner-A") == []
    with pytest.raises(ValueError):
        vault.load_approved("owner-A", profile, "https://example.org")
    monkeypatch.setattr(pv.time, "time", lambda: now)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE profiles SET ciphertext=? WHERE profile_id=?", (b"tampered", profile))
    with pytest.raises(ValueError):
        vault.load_approved("owner-A", profile, "https://example.org")


def test_private_file_and_directory_required(tmp_path):
    public = tmp_path / "public"
    public.mkdir(mode=0o755)
    # A restrictive umask can silently create 0700 and invalidate this fixture.
    public.chmod(0o755)
    assert public.stat().st_mode & 0o077
    with pytest.raises(ValueError):
        pv.LocalProfileVault((public / "profiles.sqlite3").resolve(), os.urandom(32), "test")
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    target = public / "other.sqlite3"
    target.touch()
    alias = private / "alias.sqlite3"
    alias.symlink_to(target)
    with pytest.raises((ValueError, OSError)):
        pv.LocalProfileVault(alias, os.urandom(32), "test")
