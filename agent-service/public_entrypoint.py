"""Explicit local sandbox factory. Not the hosted owner preview entrypoint.

Use only in a separately reviewed, non-root, network-isolated test worker.
Do not bind publicly or reuse owner credentials, merchant data or live profiles.
"""
import os

import psycopg
from psycopg.conninfo import conninfo_to_dict

from oauth_resource import CONFIG_KEYS
from postgres_sandbox import PostgresSandboxLedger
from public_browser_pool import PublicBrowserPool
from public_mcp import create_public_mcp_app
from public_oauth import PublicOAuthSettings, PublicOAuthVerifier
from tenant_policy import SandboxTenantGate

PUBLIC_CONFIG_KEYS = (
    "NANOU_PUBLIC_OAUTH_ISSUER", "NANOU_PUBLIC_OAUTH_JWKS_URL",
    "NANOU_PUBLIC_OAUTH_RESOURCE", "NANOU_PUBLIC_OAUTH_CLIENT_ID",
    "NANOU_PUBLIC_OAUTH_SCOPE", "NANOU_PUBLIC_OAUTH_USER_ACCESS_CLAIM",
)
BILLING_ONLY_DATABASE = "nanou_browser_sandbox_papi_webhook"
BILLING_ENV_PREFIXES = ("NANOU_PAPI_", "NANOU_PRODUCTION_BILLING_")

OWNER_ONLY_ENV = CONFIG_KEYS + (
    "NANOU_AGENT_API_KEY", "NANOU_DATABASE_URL", "NANOU_BROWSER_CDP_URL",
    "NANOU_LLM_API_KEY", "NANOU_OAUTH_REQUEST_OFFLINE_ACCESS",
)


def _public_oauth_settings(env):
    renewal = env.get("NANOU_PUBLIC_OAUTH_REQUEST_OFFLINE_ACCESS", "false")
    if renewal not in ("true", "false"):
        raise ValueError("Use true or false for public renewal discovery.")
    return PublicOAuthSettings(
        *(env[k].strip() for k in PUBLIC_CONFIG_KEYS),
        quota_admin_claim=env.get("NANOU_PUBLIC_OAUTH_ADMIN_EMAIL_CLAIM") or None,
        request_offline_access=renewal == "true",
    )


def _browser_limits(env):
    capacity = int(env.get("NANOU_PUBLIC_MAX_ACCOUNTS", "2"))
    idle = int(env.get("NANOU_PUBLIC_IDLE_SECONDS", "1800"))
    if capacity < 1 or idle < 60:
        raise ValueError("Invalid public browser capacity or timeout.")
    return {"max_accounts": capacity, "idle_seconds": idle}


def create_app():
    if os.environ.get("NANOU_PUBLIC_SANDBOX_ONLY") != "true":
        raise RuntimeError("Explicit public-sandbox-only configuration required.")
    if any(key.startswith(BILLING_ENV_PREFIXES) and value for key, value in os.environ.items()):
        raise RuntimeError("Merchant configuration must not be present in the public sandbox worker.")
    if (any(os.environ.get(k) for k in OWNER_ONLY_ENV) or
            any(k.startswith(("NANOU_CREDENTIAL_", "NANOU_PRIVATE_")) and value
                for k, value in os.environ.items())):
        raise RuntimeError("Owner configuration must not be present in the public sandbox worker.")
    if os.name != "posix" or os.geteuid() == 0:
        raise RuntimeError("Public sandbox requires a separate non-root worker.")
    try:
        settings = _public_oauth_settings(os.environ)
        limits = _browser_limits(os.environ)
        origins = frozenset(x.strip() for x in os.environ["NANOU_PUBLIC_TEST_ORIGINS"].split(",") if x.strip())
        # Validate before connecting to any database or starting a browser.
        PublicBrowserPool(origins)
        price = int(os.environ["NANOU_PUBLIC_TEST_PRICE_MGA"])
        if not 300 <= price <= 10**8:
            raise ValueError("Invalid synthetic quote.")
        dsn = os.environ["NANOU_PUBLIC_DATABASE_URL"]
        db_config = conninfo_to_dict(dsn)
        if db_config.get("dbname") == BILLING_ONLY_DATABASE:
            raise ValueError("Dedicated public runtime database required, not billing QA.")
    except (KeyError, ValueError, TypeError, psycopg.Error):
        raise RuntimeError("Incomplete or invalid dedicated sandbox configuration.") from None
    try:
        cloud = None
        if os.environ.get("NANOU_PUBLIC_CLOUD_ENABLED") == "true":
            from cloud_client import CloudSandboxClient
            if db_config.get("dbname") != "nanou_browser_sandbox_cloud":
                raise ValueError("Cloud gateway needs the same dedicated cloud ledger.")
            cloud = CloudSandboxClient(os.environ["NANOU_PUBLIC_CLOUD_GATEWAY_ORIGIN"],
                                       os.environ["NANOU_PUBLIC_CLOUD_GATEWAY_SECRET"])
        ledger = PostgresSandboxLedger(dsn, pro_price_mga=price)
        app, _, _ = create_public_mcp_app(
            PublicOAuthVerifier(settings, quota_ledger=ledger if settings.quota_admin_claim else None),
            SandboxTenantGate(ledger),
            lambda: PublicBrowserPool(origins), owner_settings=None, cloud=cloud,
            generalist=os.environ.get("NANOU_PUBLIC_GENERALIST_ENABLED") == "true", **limits,
        )
        return app
    except Exception:
        raise RuntimeError("Dedicated sandbox initialization failed.") from None
