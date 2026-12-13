"""Real PostgreSQL budget lease gate; only the disposable CI test database."""
import hashlib
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
import pytest

BASE=Path(__file__).resolve().parents[1]/"sandbox_migrations"
ACCOUNT="ab"*16


@pytest.fixture(scope="module")
def dsn():
    value=os.environ["NANOU_TEST_POSTGRES_DSN"]
    cfg=conninfo_to_dict(value)
    assert cfg["host"].startswith(("/tmp/nanou-pg-ci.","/mnt/nanou-pg"))
    assert cfg["dbname"]=="nanou_browser_sandbox_test"
    with psycopg.connect(value) as c:
        c.execute("CREATE SCHEMA IF NOT EXISTS nanou_browser_sandbox")
        for f in ("001_sandbox_ledger.sql","002_cloud_budget.sql","003_cloud_budget_snapshot.sql","004_cloud_budget_refresh.sql"):
            c.execute((BASE/f).read_text())
    return value


def reserve(c,op="workflow",account=ACCOUNT):
    return c.execute("SELECT nanou_browser_sandbox.reserve_cloud_budgeted_attempt(%s,%s,%s,%s,NULL)",
        (account,hashlib.sha256(uuid4().bytes).hexdigest(),uuid4(),op)).fetchone()[0]


def snapshot(c):
    c.execute("""
        INSERT INTO nanou_browser_sandbox.cloud_budget_snapshot(
            singleton,cf_account_tag,plan,plan_source,plan_verified_at,observed_at,utc_day,
            workers_requests,ai_neurons,browser_ms)
        VALUES(TRUE,%s,'free','verified_dashboard',statement_timestamp(),
               statement_timestamp(),(statement_timestamp() AT TIME ZONE 'UTC')::date,10,10,0)
        ON CONFLICT(singleton) DO UPDATE SET
            cf_account_tag=excluded.cf_account_tag,plan=excluded.plan,
            plan_source=excluded.plan_source,plan_verified_at=excluded.plan_verified_at,
            observed_at=excluded.observed_at,utc_day=excluded.utc_day,
            workers_requests=excluded.workers_requests,ai_neurons=excluded.ai_neurons,
            browser_ms=excluded.browser_ms
        """,(ACCOUNT,))


def test_no_snapshot_stale_and_wrong_account(dsn):
    with psycopg.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM nanou_browser_sandbox.cloud_budget_snapshot").fetchone()[0]==0
        assert reserve(c)=="budget_unverified"
        snapshot(c)
        assert reserve(c,account="cd"*16)=="budget_unverified"
        c.execute("""UPDATE nanou_browser_sandbox.cloud_budget_snapshot
            SET observed_at=statement_timestamp()-interval '16 minutes',
                plan_verified_at=statement_timestamp()-interval '16 minutes',
                utc_day=((statement_timestamp()-interval '16 minutes') AT TIME ZONE 'UTC')::date""")
        assert reserve(c)=="budget_unverified"
        snapshot(c)
        c.execute("UPDATE nanou_browser_sandbox.cloud_budget_snapshot SET plan_verified_at=statement_timestamp()-interval '25 hours'")
        assert reserve(c)=="budget_unverified"
        c.rollback()


def test_thresholds_and_successful_reservation(dsn):
    with psycopg.connect(dsn) as c:
        snapshot(c)
        c.execute("UPDATE nanou_browser_sandbox.cloud_budget_snapshot SET browser_ms=480000")
        assert reserve(c,"browser")=="quota"
        c.execute("UPDATE nanou_browser_sandbox.cloud_budget_snapshot SET ai_neurons=8000")
        assert reserve(c,"ai")=="quota"
        c.execute("UPDATE nanou_browser_sandbox.cloud_budget_snapshot SET workers_requests=80000")
        assert reserve(c)=="quota"
        snapshot(c)
        assert reserve(c)=="reserved"
        c.rollback()


def test_gateway_cannot_bypass_snapshot_or_write_metrics(dsn):
    with psycopg.connect(dsn) as c:
        c.execute("CREATE ROLE nanou_cloud_gateway NOLOGIN")
        c.execute("GRANT USAGE ON SCHEMA nanou_browser_sandbox TO nanou_cloud_gateway")
        c.execute("GRANT EXECUTE ON FUNCTION nanou_browser_sandbox.reserve_cloud_attempt(TEXT,UUID,TEXT,UUID) TO nanou_cloud_gateway")
        c.execute((BASE/"003_cloud_budget_snapshot.sql").read_text())
        snapshot(c)
        c.execute("SET LOCAL ROLE nanou_cloud_gateway")
        assert c.execute("SELECT has_function_privilege(current_user,'nanou_browser_sandbox.reserve_cloud_attempt(text,uuid,text,uuid)','EXECUTE')").fetchone()[0] is False
        assert c.execute("SELECT has_table_privilege(current_user,'nanou_browser_sandbox.cloud_budget_snapshot','UPDATE')").fetchone()[0] is False
        assert c.execute("SELECT has_table_privilege(current_user,'nanou_browser_sandbox.cloud_budget_snapshot','SELECT')").fetchone()[0] is False
        assert reserve(c)=="reserved"
        c.rollback()

def test_control_plane_monotonic_refresh_and_role_isolation(dsn):
    with psycopg.connect(dsn) as c:
        def publish(observed,plan_time,tag=ACCOUNT,workers=10,neurons=2,browser=100):
            return c.execute("""SELECT nanou_browser_sandbox.publish_cloud_budget_snapshot(
                %s,'agent_lee_attested',%s,%s,%s,%s,%s)""",
                (tag,plan_time,observed,workers,neurons,browser)).fetchone()[0]
        from datetime import timedelta, timezone
        now=c.execute("SELECT statement_timestamp()").fetchone()[0]
        midnight=now.astimezone(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
        if now-midnight<timedelta(seconds=1):
            c.execute("SELECT pg_sleep(1)")
            now=c.execute("SELECT statement_timestamp()").fetchone()[0]
        obs=now-timedelta(milliseconds=500)
        assert publish(obs,obs-timedelta(minutes=1))=="published"
        assert publish(obs,obs-timedelta(minutes=1))=="out_of_order_or_wrong_account"
        assert publish(now,obs-timedelta(minutes=1),tag="cd"*16)=="out_of_order_or_wrong_account"
        assert publish(now,obs-timedelta(minutes=1),workers=1,neurons=1,browser=0)=="published"
        assert c.execute("SELECT workers_requests,ai_neurons,browser_ms FROM nanou_browser_sandbox.cloud_budget_snapshot").fetchone()==(10,2,100)
        assert publish(now,now-timedelta(hours=25))=="invalid_or_stale"
        c.execute("CREATE ROLE nanou_cloud_gateway NOLOGIN")
        c.execute("GRANT USAGE ON SCHEMA nanou_browser_sandbox TO nanou_cloud_gateway")
        c.execute("SET LOCAL ROLE nanou_cloud_gateway")
        assert c.execute("""SELECT has_function_privilege(current_user,
            'nanou_browser_sandbox.publish_cloud_budget_snapshot(text,text,timestamptz,timestamptz,bigint,numeric,bigint)','EXECUTE')""").fetchone()[0] is False
        c.rollback()

def test_api_managed_role_grant_separation(dsn):
    with psycopg.connect(dsn) as c:
        c.execute("CREATE ROLE nanou_cloud_gateway_runtime LOGIN")
        c.execute("CREATE ROLE nanou_cloud_budget_publisher LOGIN")
        c.execute((BASE/"005_cloud_runtime_roles.sql").read_text())
        for role,allowed,denied in (
            ("nanou_cloud_gateway_runtime","reserve_cloud_budgeted_attempt(text,text,uuid,text,uuid)","publish_cloud_budget_snapshot(text,text,timestamptz,timestamptz,bigint,numeric,bigint)"),
            ("nanou_cloud_budget_publisher","publish_cloud_budget_snapshot(text,text,timestamptz,timestamptz,bigint,numeric,bigint)","reserve_cloud_budgeted_attempt(text,text,uuid,text,uuid)")
        ):
            assert c.execute("SELECT has_function_privilege(%s,%s,'EXECUTE')",(role,"nanou_browser_sandbox."+allowed)).fetchone()[0] is True
            assert c.execute("SELECT has_function_privilege(%s,%s,'EXECUTE')",(role,"nanou_browser_sandbox."+denied)).fetchone()[0] is False
            assert c.execute("SELECT has_table_privilege(%s,'nanou_browser_sandbox.accounts','SELECT')",(role,)).fetchone()[0] is False
        c.rollback()
