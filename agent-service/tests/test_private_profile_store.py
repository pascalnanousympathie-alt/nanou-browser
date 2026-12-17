import copy
import os
import time

import pytest
from cryptography.exceptions import InvalidTag
from private_profile_store import _seal, _open, _metadata, parse_key, validate_dsn, PostgresProfileStore

ORIGIN = "https://example.org"
OWNER = "synthetic-owner"
STATE = {"cookies": [{"name": "demo_session", "value": "synthetic-cookie-not-a-login",
                    "domain": "example.org", "path": "/", "expires": -1, "httpOnly": True,
                    "secure": True, "sameSite": "Lax"}],
         "origins": [{"origin": ORIGIN, "localStorage": [{"name": "demo", "value": "synthetic-state"}]}]}


def test_sealed_profile_owner_origin_key_and_metadata():
    key = os.urandom(32)
    record = {"profile_id": "cb0c9c0a-b2a0-4a44-bab0-d023e78998fa", "origin": ORIGIN,
              "expires_at": int(time.time()) + 120, "state": STATE}
    blob = _seal(record, key, OWNER, ORIGIN)
    assert b"synthetic-cookie" not in blob and b"synthetic-state" not in blob
    assert _open(blob, key, OWNER, ORIGIN)["state"] == STATE
    assert set(_metadata(record)) == {"profile_id", "origin", "expires_at", "available"}
    for bad_key, owner, origin in [(os.urandom(32), OWNER, ORIGIN),
                                  (key, "different-owner", ORIGIN),
                                  (key, OWNER, "https://other.example")]:
        with pytest.raises(InvalidTag):
            _open(blob, bad_key, owner, origin)
    with pytest.raises(InvalidTag):
        _open(blob[:-1] + bytes([blob[-1] ^ 1]), key, OWNER, ORIGIN)
    invalid = copy.deepcopy(record)
    invalid["state"]["cookies"][0]["domain"] = ".example.org"
    with pytest.raises(ValueError):
        _seal(invalid, key, OWNER, ORIGIN)


def test_config_is_opt_in_and_rejects_unsafe_database(monkeypatch):
    monkeypatch.delenv("NANOU_PRIVATE_PROFILE_ENABLED", raising=False)
    assert PostgresProfileStore.from_environment() is None
    with pytest.raises(ValueError):
        parse_key("not-a-key")
    for dsn in ["postgresql://nanou_profile_runtime:x@db.example.org/nanou_browser_private_profiles?sslmode=require",
                "postgresql://nanou_workspace_runtime:x@db.example.org/nanou_browser_private_workspace?sslmode=verify-full"]:
        with pytest.raises(ValueError):
            validate_dsn(dsn)
    monkeypatch.setenv("NANOU_PRIVATE_PROFILE_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_PROFILE_DATABASE_URL", "")
    with pytest.raises(ValueError):
        PostgresProfileStore.from_environment()
