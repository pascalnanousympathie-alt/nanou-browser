"""Only synthetic inputs. No outbound service, DB session or browser startup."""
import os
from types import SimpleNamespace

import preprod_probe as probe
import pytest
from preprod_storage import DATABASE, ROLE, check_connection, connection_options
from starlette.testclient import TestClient

HOST = "ep-fixture.qa.neon.tech"


def configuration(host=HOST, db=DATABASE, user=ROLE, suffix="sslmode=require"):
    return {"NANOU_QA_DB_HOST": HOST,
            "NANOU_QA_DATABASE_URL": f"postgresql://{user}:synthetic@{host}/{db}?{suffix}"}


def test_tls_is_mandatory_and_bound_to_sandbox():
    params = connection_options(configuration())
    assert params["sslmode"] == "verify-full" and params["sslrootcert"] == "system"
    assert params["channel_binding"] == "require"
    for cfg in [
        {}, configuration(host="ep-other.qa.neon.tech"), configuration(user="nanou_profile_runtime"),
        configuration(user="nanou_preprod_profiles"),
        configuration(db="nanou_browser_private_profiles"), configuration(user="postgres"),
        configuration(suffix="sslmode=disable"), configuration(suffix="sslmode=require&channel_binding=disable"),
        configuration(suffix="sslmode=verify-full&hostaddr=127.0.0.1"),
        configuration(suffix="sslmode=require&options=invalid"),
        configuration(suffix="sslmode=require&sslrootcert=custom")
    ]:
        with pytest.raises(ValueError, match="Dedicated TLS connection required"):
            connection_options(cfg)
    with pytest.raises(ValueError, match="TLS required"):
        check_connection(SimpleNamespace(pgconn=SimpleNamespace(ssl_in_use=False)))


def test_no_remote_triggers_no_owner_routes_and_no_error_disclosure(monkeypatch):
    calls = []

    async def fail(result, env):
        assert "NANOU_QA_DATABASE_URL" not in os.environ and env["NANOU_QA_DATABASE_URL"]
        calls.append(1)
        result["chromium"] = "running"
        raise RuntimeError("synthetic diagnostic must stay private")

    monkeypatch.setenv("NANOU_QA_PROBE_ONLY", "true")
    monkeypatch.setenv("NANOU_QA_DATABASE_URL", "synthetic")
    monkeypatch.setattr(probe, "checks", fail)
    monkeypatch.setattr(probe.os, "geteuid", lambda: 1001, raising=False)
    with TestClient(probe.app) as c:
        for path in ["/", "/mcp", "/api/profile", "/human", "/docs", "/run"]:
            assert c.post(path).status_code == c.get(path).status_code == 404
        assert c.post("/healthz").status_code == 405
        for _ in range(3):
            r = c.get("/healthz")
            assert r.json()["qa"]["chromium"] == "fail" and r.json()["qa"]["check"] == "failed"
            assert "synthetic" not in r.text and "postgresql" not in r.text
            assert r.headers["cache-control"] == "no-store"
    assert calls == [1]


def test_refuse_root_or_inherited_owner_configuration(monkeypatch):
    monkeypatch.setenv("NANOU_QA_PROBE_ONLY", "true")
    for uid, inherited in [(0, ""), (1001, "NANOU_PRIVATE_PROFILE_ENABLED"),
                           (1001, "NANOU_PUBLIC_DATABASE_URL"), (1001, "NANOU_OAUTH_CLIENT_ID")]:
        with monkeypatch.context() as m:
            m.setattr(probe.os, "geteuid", lambda uid=uid: uid, raising=False)
            if inherited:
                m.setenv(inherited, "fixture")
            with pytest.raises(RuntimeError, match="Dedicated non-root"), TestClient(probe.app):
                pytest.fail("must not open")
