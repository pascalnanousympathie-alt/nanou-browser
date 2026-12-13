"""Admin exemption is a private, verified identity lease, not paid Pro."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from commercial_store import SandboxLedger, account_id
from public_oauth import PublicOAuthVerifier
from test_public_mcp import CONFIG, issue, keys

EMAIL = "fixture-admin@example.org"
CLAIM = "https://public-browser.example.org/claims/verified_google_email"
SUB = "google-oauth2|synthetic-admin"
A = account_id(CONFIG.issuer, SUB)
B = account_id(CONFIG.issuer, "google-oauth2|other-subject")


def install(ledger, now):
    with ledger._transaction() as db:
        db.execute("INSERT INTO quota_admins(email) VALUES(?)", (EMAIL,))
        ledger._ensure_account(db, A)
        db.execute("INSERT INTO monthly_usage(account_id,month,used) VALUES(?,?,1000)",
                   (A, now.strftime("%Y-%m")))


def test_allowlist_lease_revocation_and_audit(tmp_path):
    ledger = SandboxLedger(tmp_path/"admins.sqlite", pro_price_mga=25000)
    now = datetime.now(timezone.utc)
    exp = int(now.timestamp()) + 1800
    install(ledger, now)
    assert not ledger.consume(A, now)["allowed"]
    assert ledger.sync_quota_admin(A, EMAIL.upper(), exp, now)
    assert ledger.usage(A, now)["plan"] == "admin"
    assert ledger.usage(A, now)["limit"] is None
    assert ledger.consume(A, now)["used"] == 1001
    assert not ledger.sync_quota_admin(B, EMAIL, exp, now)
    assert ledger.usage(B, now)["plan"] == "free"
    assert not ledger.sync_quota_admin(A, "wrong@example.org", exp, now)
    assert not ledger.consume(A, now)["allowed"]
    assert ledger.sync_quota_admin(A, EMAIL, exp, now)
    assert ledger.usage(A, now+timedelta(minutes=16))["plan"] == "free"
    assert ledger.sync_quota_admin(A, EMAIL, exp, now)
    with ledger._transaction() as db:
        db.execute("DELETE FROM quota_admins WHERE email=?", (EMAIL,))
    assert not ledger.consume(A, now)["allowed"]


def test_signed_oauth_google_identity_only(tmp_path, keys):
    ledger = SandboxLedger(tmp_path/"oauth.sqlite", pro_price_mga=25000)
    now = datetime.now(timezone.utc)
    install(ledger, now)
    settings = replace(CONFIG, quota_admin_claim=CLAIM)
    verifier = PublicOAuthVerifier(settings, quota_ledger=ledger)
    async def jwks():
        return {"keys": [keys[1]]}
    verifier._fetch_jwks = jwks

    async def exercise():
        good = {"email": EMAIL, "email_verified": True, "connection":"google-oauth2"}
        assert await verifier.authenticate(issue(keys, SUB, **{CLAIM: {**good,"email_verified":False}}))
        assert ledger.usage(A, now)["plan"] == "free"
        assert await verifier.authenticate(issue(keys, SUB, email=EMAIL, email_verified=True))
        assert ledger.usage(A, now)["plan"] == "free"
        assert await verifier.authenticate(issue(keys, "auth0|not-google", **{CLAIM:good}))
        assert ledger.usage(A, now)["plan"] == "free"
        # The admin row has not been bound by any unverified or wrong-provider JWT.
        with ledger._transaction() as db:
            assert db.execute("SELECT account_id FROM quota_admins").fetchone()[0] is None
        assert await verifier.authenticate(issue(keys, SUB, **{CLAIM:good,"iss":"https://wrong.example.org/"})) is None
        assert await verifier.authenticate(issue(keys, SUB, **{CLAIM:good}))
        assert ledger.usage(A, now)["plan"] == "admin"
        assert await verifier.authenticate(issue(keys, "google-oauth2|other-subject", **{CLAIM:good}))
        assert ledger.usage(B, now)["plan"] == "free"
        assert await verifier.authenticate(issue(keys, SUB))
        assert ledger.usage(A, now)["plan"] == "free"
    asyncio.run(exercise())


def test_admin_claim_is_optional_and_separate():
    with pytest.raises(ValueError):
        replace(CONFIG, quota_admin_claim=CONFIG.user_access_claim)
    with pytest.raises(ValueError):
        replace(CONFIG, quota_admin_claim="https://wrong.example.org/claims/admin")
    with pytest.raises(ValueError):
        PublicOAuthVerifier(replace(CONFIG, quota_admin_claim=CLAIM))
