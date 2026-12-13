"""Dedicated PostgreSQL sandbox backend for the existing billing/ownership contract.

No default DSN or production import. It serializes reference ledger transactions
with a database-local advisory lock; this is not a production-scale metering
architecture. Never connect it to an existing merchant or hosted database.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import re

from commercial_store import SandboxLedger
import psycopg
from psycopg.conninfo import conninfo_to_dict

MIGRATION = Path(__file__).with_name("sandbox_migrations") / "001_sandbox_ledger.sql"
ADMIN_MIGRATION = MIGRATION.with_name("006_admin_quota_allowlist.sql")
PAPI_MIGRATION = MIGRATION.with_name("007_papi_checkout_receipts.sql")


class _LedgerRow(tuple):
    """Compatibility for the ledger's existing positional and named reads."""
    def __new__(cls, values, names):
        row = super().__new__(cls, values)
        row._names = names
        return row

    def keys(self):
        return self._names

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                key = self._names.index(key)
            except ValueError:
                raise KeyError(key) from None
        return super().__getitem__(key)


def _row_factory(cursor):
    names = tuple(c.name for c in (cursor.description or ()))
    return lambda values: _LedgerRow(values, names)


class _LedgerConnection:
    """Only for trusted static ledger SQL; not a generic user-query interface."""
    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, params=()):
        # All statements are the repository's static SQL. Parameters are
        # separately bound by psycopg; no user-supplied SQL is accepted.
        return self._connection.execute(sql.replace("?", "%s"), params)


class PostgresSandboxLedger(SandboxLedger):
    def __init__(self, dsn: str, *, pro_price_mga: int, initialize: bool = True):
        if type(pro_price_mga) is not int or not 300 <= pro_price_mga <= 10**8:
            raise ValueError("An explicit server-side MGA price is required.")
        try:
            settings = conninfo_to_dict(dsn)
        except (ValueError, TypeError, psycopg.Error):
            raise ValueError("Invalid dedicated sandbox connection settings.") from None
        if (not settings.get("host") or not settings.get("user")
                or not re.fullmatch(r"nanou_browser_sandbox(?:_[a-z0-9_]{1,32})?", settings.get("dbname", ""))
                or settings.get("service") or settings.get("options")):
            raise ValueError("A separate, explicitly named sandbox database is required.")
        self._dsn = dsn
        self.pro_price_mga = pro_price_mga
        with self._connection() as db:
            if initialize:
                db.execute("CREATE SCHEMA IF NOT EXISTS nanou_browser_sandbox")
                for migration in (MIGRATION, ADMIN_MIGRATION, PAPI_MIGRATION):
                    for statement in migration.read_text(encoding="utf-8").split(";"):
                        if statement.strip():
                            db.execute(statement)
            else:
                # Stable webhook runtime: bootstrap separately, no runtime DDL.
                for table in ("accounts", "quota_admins", "monthly_usage", "sandbox_orders",
                              "sandbox_checkout_attempts", "sandbox_verified_callbacks"):
                    db.execute(f"SELECT 1 FROM {table} LIMIT 0")

    @contextmanager
    def _connection(self):
        # Dedicated, short-lived connections for offline sandbox validation.
        # A database-local transaction lock also protects check-then-write
        # operations, including quota consumption and duplicate settlement.
        with psycopg.connect(self._dsn, row_factory=_row_factory,
                             connect_timeout=5, application_name="nanou-sandbox-ledger") as conn:
            conn.execute("SET LOCAL lock_timeout = '10s'")
            conn.execute("SET LOCAL statement_timeout = '15s'")
            conn.execute("SET LOCAL search_path = nanou_browser_sandbox, pg_catalog")
            conn.execute("SELECT pg_advisory_xact_lock(7610442019861631)")
            yield _LedgerConnection(conn)

    @contextmanager
    def _transaction(self):
        with self._connection() as db:
            yield db
