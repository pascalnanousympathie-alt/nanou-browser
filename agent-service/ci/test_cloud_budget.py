"""Real private PostgreSQL concurrency and admission tests. No cloud keys."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
import os

import psycopg
from psycopg.conninfo import conninfo_to_dict
import pytest

BASE=Path(__file__).resolve().parents[1]/"sandbox_migrations"

@pytest.fixture(scope="module")
def dsn():
    value=os.environ["NANOU_TEST_POSTGRES_DSN"]
    cfg=conninfo_to_dict(value)
    # Only the existing disposable Unix-socket CI/test cluster is permitted.
    assert cfg["host"].startswith(("/tmp/nanou-pg-ci.","/mnt/nanou-pg"))
    assert cfg["dbname"]=="nanou_browser_sandbox_test"
    with psycopg.connect(value) as c:
        c.execute("CREATE SCHEMA IF NOT EXISTS nanou_browser_sandbox")
        c.execute((BASE/"001_sandbox_ledger.sql").read_text())
        c.execute((BASE/"002_cloud_budget.sql").read_text())
        c.execute("SET LOCAL search_path TO nanou_browser_sandbox,pg_catalog")
        # Unique module uses a fresh CI database: don't erase unexpected data.
        assert c.execute("SELECT count(*) FROM cloud_reservations").fetchone()[0]==0
    return value


def reserve(dsn,account,request_id,operation,target=None):
    with psycopg.connect(dsn) as c:
        return c.execute("SELECT nanou_browser_sandbox.reserve_cloud_attempt(%s,%s,%s,%s)",
                         (account,request_id,operation,target)).fetchone()[0]


def owner():
    import hashlib
    return hashlib.sha256(uuid4().bytes).hexdigest()


def test_replay_global_cap_and_monthly_credits(dsn):
    a=owner()
    same=uuid4()
    with ThreadPoolExecutor(max_workers=8) as pool:
        values=list(pool.map(lambda _:reserve(dsn,a,same,"ai"),range(12)))
    assert values.count("reserved")==1 and values.count("duplicate")==11
    assert [reserve(dsn,a,uuid4(),"ai") for _ in range(3)]==["reserved","reserved","quota"]
    accounts=[owner() for _ in range(30)]
    with ThreadPoolExecutor(max_workers=10) as pool:
        values=list(pool.map(lambda x:reserve(dsn,x,uuid4(),"ai"),accounts))
    assert values.count("reserved")==17 and values.count("quota")==13
    with psycopg.connect(dsn) as c:
        assert c.execute("SELECT used FROM nanou_browser_sandbox.cloud_daily_usage WHERE operation='ai'").fetchone()[0]==20
        assert c.execute("SELECT used FROM nanou_browser_sandbox.monthly_usage WHERE account_id=%s",(a,)).fetchone()[0]==3


def test_owner_workflow_and_global_browser_limit(dsn):
    a,b,c=owner(),owner(),owner()
    wf=uuid4()
    assert reserve(dsn,a,wf,"workflow")=="reserved"
    assert reserve(dsn,b,uuid4(),"workflow_status",wf)=="unavailable"
    assert reserve(dsn,a,uuid4(),"workflow_status",wf)=="reserved"
    assert reserve(dsn,a,uuid4(),"browser")=="reserved"
    assert reserve(dsn,a,uuid4(),"browser")=="quota"
    assert reserve(dsn,b,uuid4(),"browser")=="reserved"
    assert reserve(dsn,c,uuid4(),"browser")=="quota"
    assert reserve(dsn,c,uuid4(),"invalid")=="invalid"
    # The cloud cap applies to Pro as well; monthly Free cap is preserved.
    d=owner()
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO nanou_browser_sandbox.accounts(account_id) VALUES(%s)",(d,))
        conn.execute("INSERT INTO nanou_browser_sandbox.monthly_usage(account_id,month,used) VALUES(%s,to_char(statement_timestamp() AT TIME ZONE 'UTC','YYYY-MM'),1000)",(d,))
    assert reserve(dsn,d,uuid4(),"workflow")=="quota"


def test_least_privilege_gateway_role(dsn):
    # All role/schema changes below are inside a rolled-back transaction
    # in the already-guarded private local CI database.
    with psycopg.connect(dsn) as c:
        c.execute("CREATE ROLE nanou_cloud_probe_ci NOLOGIN")
        c.execute("GRANT USAGE ON SCHEMA nanou_browser_sandbox TO nanou_cloud_probe_ci")
        c.execute("GRANT EXECUTE ON FUNCTION nanou_browser_sandbox.reserve_cloud_attempt(TEXT,UUID,TEXT,UUID) TO nanou_cloud_probe_ci")
        c.execute("SET LOCAL ROLE nanou_cloud_probe_ci")
        assert c.execute("SELECT has_table_privilege(current_user,'nanou_browser_sandbox.accounts','SELECT')").fetchone()[0] is False
        assert c.execute("SELECT has_table_privilege(current_user,'nanou_browser_sandbox.monthly_usage','UPDATE')").fetchone()[0] is False
        assert c.execute("SELECT nanou_browser_sandbox.reserve_cloud_attempt(%s,%s,'workflow',NULL)",(owner(),uuid4())).fetchone()[0]=="reserved"
        c.rollback()
