"""Fail closed before public MCP startup can mix with merchant QA."""
import pytest

import public_entrypoint as entry


@pytest.fixture
def configured(monkeypatch):
    for key in tuple(entry.os.environ):
        if key.startswith("NANOU_") or key in entry.OWNER_ONLY_ENV:
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(entry.os, "geteuid", lambda: 10001)
    monkeypatch.setenv("NANOU_PUBLIC_SANDBOX_ONLY", "true")
    for key in entry.PUBLIC_CONFIG_KEYS:
        monkeypatch.setenv(key, "synthetic-configuration")
    monkeypatch.setenv("NANOU_PUBLIC_TEST_ORIGINS", "https://example.invalid")
    monkeypatch.setenv("NANOU_PUBLIC_TEST_PRICE_MGA", "300")
    monkeypatch.setenv("NANOU_PUBLIC_DATABASE_URL",
                       "host=db.example user=runtime dbname=nanou_browser_sandbox_test sslmode=verify-full")
    monkeypatch.setattr(entry, "PublicOAuthSettings", lambda *args, **kwargs: object())
    monkeypatch.setattr(entry, "PublicBrowserPool", lambda *args: object())
    def forbidden(*args, **kwargs):
        pytest.fail("Refused configuration must not access the database.")
    monkeypatch.setattr(entry, "PostgresSandboxLedger", forbidden)


@pytest.mark.parametrize("key", [
    "NANOU_PAPI_SANDBOX_API_KEY",
    "NANOU_PAPI_SANDBOX_SIGNING_SECRET",
    "NANOU_PAPI_WEBHOOK_DATABASE_URL",
    "NANOU_PAPI_WEBHOOK_HOST_MODE",
    "NANOU_PRODUCTION_BILLING_ENABLED",
])
def test_public_worker_refuses_merchant_configuration(configured, monkeypatch, key):
    monkeypatch.setenv(key, "synthetic-value")
    with pytest.raises(RuntimeError, match="Merchant configuration must not be present"):
        entry.create_app()


@pytest.mark.parametrize("dsn", [
    "host=db.example user=runtime dbname=nanou_browser_sandbox_papi_webhook sslmode=verify-full",
    "postgresql://runtime@db.example/nanou_browser_sandbox_papi_webhook?sslmode=verify-full",
])
def test_public_worker_refuses_billing_qa_database(configured, monkeypatch, dsn):
    monkeypatch.setenv("NANOU_PUBLIC_DATABASE_URL", dsn)
    with pytest.raises(RuntimeError, match="Incomplete or invalid dedicated sandbox configuration"):
        entry.create_app()
