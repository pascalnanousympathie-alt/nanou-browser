"""Real SQL admin exemption test in the disposable Unix-socket CI database."""
from pathlib import Path
import hashlib
import os
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict


def test_admin_bypasses_individual_credits_but_not_global_cap():
    dsn=os.environ["NANOU_TEST_POSTGRES_DSN"]
    cfg=conninfo_to_dict(dsn)
    assert cfg["host"].startswith(("/tmp/nanou-pg-ci.","/mnt/nanou-pg"))
    assert cfg["dbname"]=="nanou_browser_sandbox_test"
    base=Path(__file__).resolve().parents[1]/"sandbox_migrations"
    owner=lambda:hashlib.sha256(uuid4().bytes).hexdigest()
    a,b=owner(),owner()
    with psycopg.connect(dsn) as c:
        c.execute("CREATE SCHEMA IF NOT EXISTS nanou_browser_sandbox")
        for f in ("001_sandbox_ledger.sql","002_cloud_budget.sql","006_admin_quota_allowlist.sql","007_admin_cloud_quota.sql"):
            c.execute((base/f).read_text())
        def reserve(account):
            return c.execute("SELECT nanou_browser_sandbox.reserve_cloud_attempt(%s,%s,'workflow',NULL)",
                             (account,uuid4())).fetchone()[0]
        for account in (a,b):
            c.execute("INSERT INTO nanou_browser_sandbox.accounts(account_id) VALUES(%s)",(account,))
            c.execute("""INSERT INTO nanou_browser_sandbox.monthly_usage(account_id,month,used)
                         VALUES(%s,to_char(statement_timestamp() AT TIME ZONE 'UTC','YYYY-MM'),1000)""",(account,))
        c.execute("""INSERT INTO nanou_browser_sandbox.quota_admins(email,account_id,valid_until)
                     VALUES(%s,%s,extract(epoch FROM statement_timestamp())::bigint+600)""",
                  ("synthetic-"+uuid4().hex+"@example.org",a))
        assert reserve(b)=="quota"
        assert [reserve(a) for _ in range(3)]==["reserved"]*3
        assert c.execute("SELECT used FROM nanou_browser_sandbox.monthly_usage WHERE account_id=%s",(a,)).fetchone()[0]==1003
        c.execute("UPDATE nanou_browser_sandbox.quota_admins SET valid_until=0 WHERE account_id=%s",(a,))
        assert reserve(a)=="quota"
        c.execute("UPDATE nanou_browser_sandbox.quota_admins SET valid_until=extract(epoch FROM statement_timestamp())::bigint+600 WHERE account_id=%s",(a,))
        count=c.execute("SELECT used FROM nanou_browser_sandbox.cloud_daily_usage WHERE operation='workflow' AND day=(statement_timestamp() AT TIME ZONE 'UTC')::date").fetchone()[0]
        assert 3<=count<=10
        for _ in range(10-count):
            assert reserve(a)=="reserved"
        assert reserve(a)=="quota"
        c.rollback()
