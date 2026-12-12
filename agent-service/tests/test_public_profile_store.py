"""Synthetic profile state only. No real browser, login or provider account."""
import copy
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

import pytest

from commercial_store import SandboxLedger, account_id
from profile_consent import ProfileConsentRegistry
from public_profile_store import SandboxProfileStore
from public_runtime import PRINCIPAL
from tenant_policy import TenantContext


ORIGIN = "https://example.org"
OTHER_ORIGIN = "https://example.com"
STATE = {
    "cookies": [{
        "name": "demo_session", "value": "synthetic-not-a-real-login-123",
        "domain": "example.org", "path": "/", "expires": -1,
        "httpOnly": True, "secure": True, "sameSite": "Lax",
    }],
    "origins": [{"origin": ORIGIN, "localStorage": [
        {"name": "demo", "value": "synthetic-preferences-only-456"}
    ]}],
}


@pytest.fixture(params=["sqlite", "postgres"])
def env(request, tmp_path):
    if request.param == "postgres":
        dsn = os.environ.get("NANOU_TEST_POSTGRES_DSN")
        if not dsn:
            pytest.skip("requires dedicated PostgreSQL sandbox test database")
        from postgres_sandbox import PostgresSandboxLedger
        def reopen():
            return PostgresSandboxLedger(dsn, pro_price_mga=25000)
    else:
        path = tmp_path / "sandbox.sqlite"
        def reopen():
            return SandboxLedger(path, pro_price_mga=25000)
    ledger = reopen()
    a = TenantContext(account_id("https://issuer.example/", str(uuid4())))
    b = TenantContext(account_id("https://issuer.example/", str(uuid4())))
    keys = {"test-v1": os.urandom(32)}
    consent = ProfileConsentRegistry()
    store = SandboxProfileStore(ledger, keys=keys, active_key="test-v1",
                                test_origins=frozenset({ORIGIN, OTHER_ORIGIN}), consent=consent)
    return ledger, reopen, a, b, keys, consent, store


def save(store, ctx, state=STATE, ttl=86400):
    sid = str(uuid4())
    permit = store.consent.issue_after_human_confirmation(ctx, "save", ORIGIN, sid)
    return store.save_approved(ctx, ORIGIN, state, session_id=sid, permit_id=permit, ttl_seconds=ttl)


def restore(store, ctx, profile, origin=ORIGIN):
    permit = store.consent.issue_after_human_confirmation(ctx, "restore", origin, profile)
    return store.load_approved(ctx, profile, origin, permit_id=permit)


def test_encryption_reopen_metadata_and_revoke(env):
    ledger, reopen, a, b, keys, _, store = env
    record = save(store, a)
    assert set(record) == {"profile_id", "origin", "expires_at"}
    pid = record["profile_id"]
    with ledger._connection() as db:
        row = db.execute("SELECT nonce,ciphertext FROM sandbox_encrypted_profiles WHERE owner_id=? AND profile_id=?",
                         (a.account, pid)).fetchone()
    assert len(row[0]) == 12 and len(row[1]) > 16
    for marker in (b"synthetic-not-a-real-login-123", b"synthetic-preferences-only-456"):
        assert marker not in bytes(row[1])
    reopened = SandboxProfileStore(reopen(), keys=keys, active_key="test-v1",
                                  test_origins=store.test_origins, consent=ProfileConsentRegistry())
    assert reopened.list_metadata(a) == [record]
    assert reopened.list_metadata(b) == []
    assert restore(reopened, a, pid) == STATE
    with pytest.raises(ValueError):
        restore(reopened, b, pid)
    with pytest.raises(ValueError):
        restore(reopened, a, pid, OTHER_ORIGIN)
    assert not reopened.revoke(b, pid)
    assert reopened.revoke(a, pid)
    assert reopened.list_metadata(a) == []
    with pytest.raises(ValueError):
        restore(reopened, a, pid)


def test_consent_single_use_bound_and_no_model_access(env):
    _, _, a, b, _, consent, store = env
    sid = str(uuid4())
    permit = consent.issue_after_human_confirmation(a, "save", ORIGIN, sid)
    for ctx, origin, target in ((b, ORIGIN, sid), (a, OTHER_ORIGIN, sid), (a, ORIGIN, str(uuid4()))):
        with pytest.raises(ValueError):
            store.save_approved(ctx, origin, STATE, session_id=target, permit_id=permit)
    with pytest.raises(ValueError):
        consent.consume(a, "restore", ORIGIN, sid, permit)
    reset = PRINCIPAL.set(a)
    try:
        with pytest.raises(ValueError):
            consent.issue_after_human_confirmation(a, "save", ORIGIN, sid)
        with pytest.raises(ValueError):
            store.save_approved(a, ORIGIN, STATE, session_id=sid, permit_id=permit)
        with pytest.raises(ValueError):
            store.list_metadata(a)
    finally:
        PRINCIPAL.reset(reset)
    record = store.save_approved(a, ORIGIN, STATE, session_id=sid, permit_id=permit)
    with pytest.raises(ValueError):
        store.save_approved(a, ORIGIN, STATE, session_id=sid, permit_id=permit)
    pid = record["profile_id"]
    rp = consent.issue_after_human_confirmation(a, "restore", ORIGIN, pid)
    assert store.load_approved(a, pid, ORIGIN, permit_id=rp) == STATE
    with pytest.raises(ValueError):
        store.load_approved(a, pid, ORIGIN, permit_id=rp)


def test_expired_permit_and_profile(env, monkeypatch):
    import profile_consent as pc
    import public_profile_store as ps
    _, _, a, _, _, consent, store = env
    sid = str(uuid4())
    monotonic = pc.time.monotonic()
    p = consent.issue_after_human_confirmation(a, "save", ORIGIN, sid)
    with monkeypatch.context() as patch:
        patch.setattr(pc.time, "monotonic", lambda: monotonic + 61)
        with pytest.raises(ValueError):
            store.save_approved(a, ORIGIN, STATE, session_id=sid, permit_id=p)
    stamp = int(ps.time.time())
    record = save(store, a, ttl=60)
    with monkeypatch.context() as patch:
        patch.setattr(ps.time, "time", lambda: stamp + 61)
        assert store.list_metadata(a) == []
        with pytest.raises(ValueError):
            restore(store, a, record["profile_id"])
    # A real prune uses the normal clock; do not change other accounts' test state.
    assert store.revoke(a, record["profile_id"])


def test_key_rotation_and_authenticated_metadata_tamper(env):
    ledger, reopen, a, _, keys, _, store = env
    record = save(store, a)
    pid = record["profile_id"]
    new_key = os.urandom(32)
    rotated = SandboxProfileStore(reopen(), keys={**keys, "test-v2": new_key}, active_key="test-v2",
                                  test_origins=store.test_origins, consent=ProfileConsentRegistry())
    assert restore(rotated, a, pid) == STATE
    with ledger._connection() as db:
        row = db.execute("SELECT key_id,expires_at FROM sandbox_encrypted_profiles WHERE owner_id=? AND profile_id=?",
                         (a.account, pid)).fetchone()
    assert row[0] == "test-v2" and row[1] == record["expires_at"]
    retired = SandboxProfileStore(reopen(), keys={"test-v2": new_key}, active_key="test-v2",
                                  test_origins=store.test_origins, consent=ProfileConsentRegistry())
    assert restore(retired, a, pid) == STATE
    with pytest.raises(ValueError):
        restore(store, a, pid)
    with ledger._transaction() as db:
        db.execute("UPDATE sandbox_encrypted_profiles SET expires_at=expires_at+60 WHERE owner_id=? AND profile_id=?",
                   (a.account, pid))
    with pytest.raises(ValueError):
        restore(retired, a, pid)
    assert retired.revoke(a, pid)


def test_rejects_cross_origin_and_unsupported_state(env):
    _, _, a, _, _, _, store = env
    for field in ("cross-origin", "insecure", "parent-domain", "indexedDB", "oversized"):
        state = copy.deepcopy(STATE)
        if field == "cross-origin":
            state["origins"][0]["origin"] = OTHER_ORIGIN
        elif field == "insecure":
            state["cookies"][0]["secure"] = False
        elif field == "parent-domain":
            state["cookies"][0]["domain"] = ".example.org"
        elif field == "indexedDB":
            state["origins"][0]["indexedDB"] = []
        else:
            state["origins"][0]["localStorage"][0]["value"] = "a" * 17000
        with pytest.raises(ValueError):
            save(store, a, state)
    assert store.list_metadata(a) == []


def test_atomic_profile_limit(env):
    _, _, a, b, _, _, store = env
    # Nine existing rows; concurrent permits may attempt to fill the last slot.
    for _ in range(9):
        save(store, a)
    def try_save(_):
        try:
            save(store, a)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(try_save, range(3)))
    assert sum(outcomes) == 1
    assert len(store.list_metadata(a)) == 10
    assert store.list_metadata(b) == []
    for row in store.list_metadata(a):
        assert store.revoke(a, row["profile_id"])
