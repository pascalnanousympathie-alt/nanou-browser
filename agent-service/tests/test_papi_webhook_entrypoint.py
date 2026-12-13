import pytest

import papi_webhook_entrypoint as entry
from test_commercial_store import SECRET
from test_papi_readback import KEY

@pytest.fixture
def configured(monkeypatch):
    for k in list(entry.os.environ):
        if k.startswith("NANOU_"):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(entry.os, "geteuid", lambda: 1000)
    for k, v in {
        "NANOU_PAPI_WEBHOOK_SANDBOX_ONLY": "true",
        "NANOU_PAPI_DEDICATED_SHOP_VERIFIED": "true",
        "NANOU_PAPI_SANDBOX_SHOP_CODE": "NBSBX",
        "NANOU_PAPI_SANDBOX_API_KEY": KEY,
        "NANOU_PAPI_SANDBOX_SIGNING_SECRET": SECRET,
        "NANOU_PAPI_WEBHOOK_DATABASE_URL": "host=db.example user=runtime dbname=nanou_browser_sandbox_papi_webhook sslmode=verify-full",
    }.items():
        monkeypatch.setenv(k, v)
    calls = []
    def ledger(dsn, **kwargs):
        calls.append(kwargs)
        return object()
    monkeypatch.setattr(entry, "PostgresSandboxLedger", ledger)
    return calls


def test_receiver_uses_dedicated_pg_without_runtime_ddl(configured):
    assert callable(entry.create_app())
    assert configured == [{"pro_price_mga": 300, "initialize": False}]


@pytest.mark.parametrize("key,value", [
    ("NANOU_PAPI_WEBHOOK_SANDBOX_ONLY", "false"),
    ("NANOU_PAPI_DEDICATED_SHOP_VERIFIED", "false"),
    ("NANOU_PAPI_SANDBOX_SHOP_CODE", "OTHER"),
    ("NANOU_PAPI_SANDBOX_SIGNING_SECRET", "bad"),
    ("NANOU_AGENT_API_KEY", "synthetic-owner"),
    ("NANOU_PUBLIC_DATABASE_URL", "synthetic-other"),
    ("NANOU_PAPI_WEBHOOK_DATABASE_URL", "host=db.example user=runtime dbname=nanou_browser_sandbox_papi_webhook sslmode=require"),
    ("NANOU_PAPI_WEBHOOK_DATABASE_URL", "host=db.example user=runtime dbname=nanou_browser_sandbox_cloud sslmode=verify-full"),
])
def test_receiver_refuses_misconfiguration_before_database(configured, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(RuntimeError):
        entry.create_app()
    assert configured == []


def test_receiver_refuses_root(configured, monkeypatch):
    monkeypatch.setattr(entry.os, "geteuid", lambda: 0)
    with pytest.raises(RuntimeError):
        entry.create_app()
    assert configured == []
