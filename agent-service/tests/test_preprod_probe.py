"""Only synthetic inputs. No outbound service, DB session or browser startup."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from types import SimpleNamespace

import preprod_probe as probe
import preprod_storage as storage
import pytest
from preprod_storage import DATABASE, ROLE, check_connection, connection_options
from starlette.testclient import TestClient

HOST = "ep-fixture.qa.neon.tech"


def test_database_burst_queues_and_releases_slots_after_failure():
    ready, release = Event(), Event()
    start = Barrier(9, timeout=5)
    lock = Lock()
    active = peak = 0

    def job(i):
        nonlocal active, peak
        start.wait()
        with storage.connection_slot():
            with lock:
                active += 1
                peak = max(peak, active)
                if active == 4:
                    ready.set()
            try:
                assert release.wait(timeout=5)
                return i
            finally:
                with lock:
                    active -= 1

    with pytest.raises(RuntimeError), storage.connection_slot():
        raise RuntimeError("simulate a disconnected client")
    with ThreadPoolExecutor(max_workers=8) as pool:
        requests = [pool.submit(job, i) for i in range(8)]
        start.wait()
        try:
            assert ready.wait(timeout=5)
        finally:
            release.set()
        assert [f.result(timeout=5) for f in requests] == list(range(8))
    assert active == 0 and peak == 4


def configuration(host=HOST, db=DATABASE, user=ROLE, suffix="sslmode=require"):
    return {"NANOU_QA_DB_HOST": HOST,
            "NANOU_QA_DATABASE_URL": f"postgresql://{user}:synthetic@{host}/{db}?{suffix}"}


def test_tls_is_mandatory_and_bound_to_sandbox():
    params = connection_options(configuration())
    assert params["sslmode"] == "verify-full" and params["sslrootcert"] == storage.TRUST_ROOTS
    assert storage.TRUST_ROOTS in {"system", "/etc/ssl/certs/ca-certificates.crt"}
    assert params["channel_binding"] == "require"
    wrapped = configuration()
    wrapped["NANOU_QA_DATABASE_URL"] = "psql '" + wrapped["NANOU_QA_DATABASE_URL"] + "'\n"
    assert connection_options(wrapped) == params
    wrapped["NANOU_QA_DATABASE_URL"] += "echo invalid"
    assert probe.database(wrapped) == "format"
    assert probe.database(configuration(user="postgres")) == "identity"
    assert probe.database(configuration(host="ep-other.qa.neon.tech")) == "endpoint"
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


def test_connection_failure_is_only_a_fixed_label(monkeypatch):
    def fail(**kwargs):
        raise probe.psycopg.OperationalError("synthetic private error")

    monkeypatch.setattr(probe.psycopg, "connect", fail)
    assert probe.database(configuration()) == "connect"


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
