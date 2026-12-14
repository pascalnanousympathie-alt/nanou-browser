"""Actual isolated PostgreSQL, restricted runtime, revision and encryption checks."""
import os
from concurrent.futures import ThreadPoolExecutor
import psycopg
import pytest
from cryptography.exceptions import InvalidTag
from private_profile_store import PostgresProfileStore

KEY = bytes(range(32))
ORIGIN = "https://example.org"
OWNER = "synthetic-ci-owner"
STATE = {"cookies": [{"name": "test_cookie", "value": "synthetic-ci-cookie",
                    "domain": "example.org", "path": "/", "expires": -1,
                    "httpOnly": True, "secure": True, "sameSite": "Lax"}],
         "origins": [{"origin": ORIGIN, "localStorage": [{"name": "test", "value": "synthetic-ci-state"}]}]}


def test_postgres_profile_reopen_and_revocation():
    dsn = os.environ["NANOU_TEST_PRIVATE_PROFILE_DSN"]
    def invoke(operation, **args):
        with psycopg.connect(dsn) as conn:
            PostgresProfileStore.verify_identity(conn)
            return PostgresProfileStore.operate_connection(conn, KEY, OWNER, ORIGIN, operation, args)
    assert invoke("status") == {"profile": None}
    def create(_):
        try:
            return invoke("save", state=STATE, expected_profile_id=None, ttl_seconds=3600)
        except ValueError:
            return {"conflict": True}
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(create, range(3)))
    winners = [x for x in results if "profile" in x]
    assert len(winners) == 1
    record = winners[0]["profile"]
    assert invoke("status") == {"profile": record}
    assert invoke("load", profile_id=record["profile_id"]) == STATE
    with psycopg.connect(dsn) as conn:
        blob = conn.execute("SELECT sealed FROM nanou_private_profiles.snapshot WHERE id=1").fetchone()[0]
        assert b"synthetic-ci-cookie" not in blob and b"synthetic-ci-state" not in blob
    with pytest.raises(InvalidTag):
        with psycopg.connect(dsn) as conn:
            PostgresProfileStore.operate_connection(conn, b"x"*32, OWNER, ORIGIN, "status", {})
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(dsn) as conn:
            conn.execute("DELETE FROM nanou_private_profiles.snapshot")
    assert invoke("revoke", profile_id=record["profile_id"]) == {"revoked": True}
    assert invoke("status") == {"profile": None}
    with pytest.raises(ValueError):
        invoke("load", profile_id=record["profile_id"])
