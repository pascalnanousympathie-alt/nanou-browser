"""Run only against a fresh, local PostgreSQL cluster owned by this test."""
import asyncio
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import preprod_probe as probe
import preprod_storage as storage
import psycopg

HOST = "ep-fixture.qa.neon.tech"
MIGRATION = Path(__file__).resolve().parents[1] / "preprod" / "01_fixture_store.sql"


def phase():
    # Only loopback is reachable. Preserve the hostname and TLS checks, but
    # use this job's disposable CA, port and address in place of a cloud endpoint.
    directory = Path.cwd()
    assert (directory / "data/PG_VERSION").exists() and directory.stat().st_uid == os.geteuid()
    actual_options = storage.connection_options
    material = os.environ.pop("QA_TEST_MATERIAL")
    password = os.environ.pop("QA_TEST_PASSWORD")
    port = int(os.environ.pop("QA_TEST_PORT"))
    cfg = {"NANOU_QA_DB_HOST": HOST, "NANOU_QA_PROFILE_KEY": material,
           "NANOU_QA_DATABASE_URL": f"postgresql://{storage.ROLE}:{password}@{HOST}/{storage.DATABASE}?sslmode=require"}

    def fixture_options(env):
        settings = actual_options(env)
        assert settings["sslmode"] == "verify-full" and settings["channel_binding"] == "require"
        return dict(settings, hostaddr="127.0.0.1", port=port, sslrootcert=str(directory / "ca.crt"))

    with patch.object(storage, "connection_options", fixture_options), \
            patch.object(probe, "connection_options", fixture_options):
        with psycopg.connect(**fixture_options(cfg)) as conn:
            storage.check_connection(conn)
            assert conn.execute("SELECT session_user,current_user").fetchone() == (
                storage.ROLE, storage.PROFILE_ROLE)
            conn.commit()
            assert conn.execute("SELECT current_user").fetchone() == (storage.ROLE,)
            assert not conn.execute("SELECT has_schema_privilege(current_user,'preview_profiles',"
                                    "'USAGE')").fetchone()[0]
            conn.rollback()
            with conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE nanou_preprod_profiles")
                try:
                    storage.check_connection(conn)
                except ValueError:
                    pass
                else:
                    raise RuntimeError("Unexpected initial role accepted")
        try:
            with psycopg.connect(**dict(fixture_options(cfg), host="wrong.invalid")):
                raise RuntimeError("Unexpected hostname accepted")
        except psycopg.OperationalError:
            pass
        results = {"check": "running", "tls_role": "blocked", "restart": "blocked"}
        asyncio.run(probe.run_once(results, cfg))
        assert results["check"] == "finished", results
        assert results["profile_batch"] == "pass" and results["profiles_completed"] == 8, results
        assert results["browser_queue"] == results["mcp_simulated_reconnect"] == "pass", results
        assert results["lost_page_recovery"] == results["free_access"] == "pass", results
        assert {"web_wallet_fixture", "mcp_grant_fixture"}.isdisjoint(results), results
        assert all(results.get(k) == "pass" for k in ("tls_role", "isolation", "encrypted_roundtrip",
                                                       "chromium")), results
        assert results["restart"] == sys.argv[1], results


def run(root):
    pg = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}
    env["PYTHONPATH"] = str(MIGRATION.parents[1])

    def command(*args):
        subprocess.run(args, cwd=root, env=env, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=80)

    command("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-keyout", "key.pem", "-out", "ca.crt", "-subj", "/CN=" + HOST,
            "-addext", "subjectAltName=DNS:" + HOST)
    (root / "key.pem").chmod(0o600)
    command(pg / "initdb", "-D", "data", "-U", "fixture_admin", "--auth-local=trust",
            "--auth-host=scram-sha-256", "--no-locale", "-E", "UTF8")
    opts = (f"-k {root} -p {port} -h 127.0.0.1 -c ssl=on "
            f"-c ssl_cert_file={root}/ca.crt -c ssl_key_file={root}/key.pem")
    ctl = [pg / "pg_ctl", "-D", "data", "-w"]
    password = os.urandom(32).hex()
    material = os.urandom(32).hex()
    for stage in ("checkpoint_saved", "restored_and_revoked"):
        command(*ctl, "-l", "server.txt", "-o", opts, "start")
        try:
            if stage == "checkpoint_saved":
                command(pg / "createdb", "-h", str(root), "-p", port, "-U", "fixture_admin", storage.DATABASE)
                with psycopg.connect(host=str(root), port=port, user="fixture_admin", dbname=storage.DATABASE) as db:
                    db.execute(MIGRATION.read_text())
                    db.execute("CREATE ROLE nanou_qa_connector LOGIN")
                    db.execute("GRANT USAGE ON SCHEMA public TO nanou_qa_connector")
                    db.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES "
                               "TO nanou_qa_connector")
                    db.execute(MIGRATION.with_name("02_qa_connector.sql").read_text())
                    db.execute("SET LOCAL password_encryption='scram-sha-256'")
                    db.execute(psycopg.sql.SQL("ALTER ROLE nanou_qa_connector PASSWORD {}").format(
                        psycopg.sql.Literal(password)))
            child = dict(env, QA_TEST_MATERIAL=material, QA_TEST_PASSWORD=password, QA_TEST_PORT=port)
            subprocess.run([sys.executable, str(Path(__file__).resolve()), stage], env=child, cwd=root,
                           check=True, timeout=160)
            print("Verified TLS, two isolated browsers and", stage)
        finally:
            command(*ctl, "-m", "fast", "stop")


if __name__ == "__main__":
    if not __debug__ or os.geteuid() == 0 or not shutil.which("pg_config"):
        raise SystemExit("Unprivileged Linux CI worker required")
    try:
        if len(sys.argv) == 1:
            with tempfile.TemporaryDirectory(prefix="nanou-pg-ci-", dir="/tmp") as scratch:
                run(Path(scratch))
        else:
            phase()
    except Exception as error:  # noqa: BLE001 - never emit driver diagnostics
        safe_step = error.args[0] if isinstance(error, AssertionError) and error.args and isinstance(
            error.args[0], dict) else {}
        print("Preproduction test failed", type(error).__name__, safe_step)
        raise SystemExit(1) from None
