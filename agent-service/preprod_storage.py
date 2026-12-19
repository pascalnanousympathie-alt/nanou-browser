"""Profile-only backend for a synthetic preproduction check. No owner tables."""
import os
import re
from contextlib import contextmanager
from threading import BoundedSemaphore

import psycopg
from commercial_store import SandboxLedger, _account
from postgres_sandbox import _LedgerConnection
from psycopg.conninfo import conninfo_to_dict
from tenant_policy import TenantContext

DATABASE = "nanou_browser_sandbox_preprod"
ROLE = "nanou_qa_connector"
PROFILE_ROLE = "nanou_preprod_profiles"
# One worker per QA instance. Queue bursts before opening new connections;
# no stateful connection is ever returned to another account.
CONNECTION_LIMIT = 4
_slots = BoundedSemaphore(CONNECTION_LIMIT)
# The QA image is Ubuntu. Bundled libpq/OpenSSL may use a different default
# trust directory. Pin the image's distribution CA bundle when present.
_CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
TRUST_ROOTS = _CA_FILE if os.path.isfile(_CA_FILE) else "system"


@contextmanager
def connection_slot():
    if not _slots.acquire(timeout=30):
        raise TimeoutError("Profile database busy. Retry later.")
    try:
        yield
    finally:
        _slots.release()


def connection_options(env):
    """Use only the pinned direct Neon hostname and the preprovisioned role."""
    try:
        host = env["NANOU_QA_DB_HOST"]
        dsn = env["NANOU_QA_DATABASE_URL"].strip()
        # A console can copy the psql example rather than the raw URI.
        # Only unwrap a single quoted URI. Never evaluate shell syntax.
        wrapped = re.fullmatch(r"psql '([^'\r\n]+)'", dsn)
        if wrapped:
            dsn = wrapped.group(1)
        if (not re.fullmatch(r"ep-[a-z0-9-]+\.[a-z0-9.-]+\.neon\.tech", host)
                or not dsn.startswith(("postgres://", "postgresql://")) or len(dsn) > 4096):
            raise ValueError
        cfg = conninfo_to_dict(dsn)
        if (set(cfg) - {"host", "user", "password", "dbname", "port", "sslmode", "channel_binding",
                        "sslrootcert"} or cfg.get("port", "5432") != "5432"
                or cfg.get("sslmode") not in ("require", "verify-full")
                or cfg.get("sslrootcert", "system") != "system"
                or cfg.get("channel_binding", "require") != "require"):
            raise ValueError
    except (KeyError, TypeError, ValueError, psycopg.Error):
        raise ValueError("Dedicated TLS connection required.") from None
    if cfg.get("host") != host:
        raise EndpointMismatch("Dedicated TLS connection required.")
    if cfg.get("dbname") != DATABASE or cfg.get("user") != ROLE or not cfg.get("password"):
        raise IdentityMismatch("Dedicated TLS connection required.")
    return dict(cfg, sslmode="verify-full", sslrootcert=TRUST_ROOTS, channel_binding="require",
                port=5432, connect_timeout=12, application_name="nanou-isolation-check")


class EndpointMismatch(ValueError):
    pass


class IdentityMismatch(ValueError):
    pass


def check_connection(conn):
    if not conn.pgconn.ssl_in_use:
        raise ValueError("TLS required.")
    conn.execute("SET LOCAL statement_timeout = '8s'")
    conn.execute("SET LOCAL lock_timeout = '3s'")
    conn.execute("SET LOCAL search_path = pg_catalog, preview_profiles")
    # Verify the actual login before activating the non-login profile role.
    # Only this membership may exist; direct table access must be absent.
    login = conn.execute("""
        SELECT session_user, current_user, current_database(), rolcanlogin, rolconnlimit,
               rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit,
               has_database_privilege(current_user,current_database(),'CREATE'),
               has_schema_privilege(current_user,'preview_profiles','USAGE,CREATE'),
               (SELECT count(*) FROM pg_auth_members WHERE member=r.oid),
               EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid
                         AND roleid='nanou_preprod_profiles'::regrole AND NOT admin_option
                         AND NOT pg_has_role(current_user,roleid,'USAGE'))
          FROM pg_roles r WHERE rolname=session_user""").fetchone()
    if login != (ROLE, ROLE, DATABASE, True, CONNECTION_LIMIT, False, False, False, 1, True):
        raise ValueError("Unexpected connector privileges.")
    conn.execute("SET LOCAL ROLE nanou_preprod_profiles")
    role = conn.execute("""
        SELECT current_user,current_database(),rolcanlogin,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,
               rolreplication,rolinherit,
               has_schema_privilege(current_user,'preview_profiles','CREATE'),
               has_database_privilege(current_user,current_database(),'CREATE'),
               EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid),
               (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='preview_profiles' AND c.relname IN ('accounts','sandbox_encrypted_profiles')
                AND c.relrowsecurity AND c.relforcerowsecurity AND c.relowner<>r.oid)
          FROM pg_roles r WHERE r.rolname=current_user""").fetchone()
    if role != (PROFILE_ROLE, DATABASE, False, False, False, False, False, False, False, False, False, False, 2):
        raise ValueError("Wrong profile role or row isolation missing.")


class ScopedProfileLedger(SandboxLedger):
    """Bind scope on every new transaction. Only trusted server code supplies ctx.

    RLS catches missing filters. This is not a boundary against arbitrary SQL
    by a compromised backend. Never accept connection or SQL parameters over HTTP.
    """
    def __init__(self, ctx, env=None):
        if not isinstance(ctx, TenantContext):
            raise TypeError("Verified account required.")
        self.owner = ctx.account
        self._settings = connection_options(os.environ if env is None else env)

    @contextmanager
    def _connection(self):
        with connection_slot(), psycopg.connect(**self._settings) as conn:
            check_connection(conn)
            conn.execute("SELECT set_config('nanou.verified_account', %s, true)", (self.owner,))
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (self.owner,))
            yield _LedgerConnection(conn)

    _transaction = _connection

    def _ensure_account(self, db, owner):
        if _account(owner) != self.owner:
            raise ValueError("Profile unavailable.")
        super()._ensure_account(db, owner)
