"""Standalone dedicated Papi Sandbox receiver; not an owner/public MCP entrypoint.

Provision a separate PostgreSQL database and restricted role before startup.
No checkout route, owner OAuth, browser, SQLite fallback or live payment mode.
"""
import os
import re

from psycopg.conninfo import conninfo_to_dict
from postgres_sandbox import PostgresSandboxLedger
from papi_sandbox_readback import PapiSandboxReadback
from papi_sandbox_webhook import create_sandbox_webhook

DB_NAME = "nanou_browser_sandbox_papi_webhook"


def create_app():
    if (os.environ.get("NANOU_PAPI_WEBHOOK_SANDBOX_ONLY") != "true"
            or os.environ.get("NANOU_PAPI_DEDICATED_SHOP_VERIFIED") != "true"
            or os.environ.get("NANOU_PAPI_SANDBOX_SHOP_CODE") != "NBSBX"):
        raise RuntimeError("Dedicated Papi sandbox configuration required.")
    if os.name != "posix" or os.geteuid() == 0:
        raise RuntimeError("Sandbox receiver requires non-root runtime.")
    if (any(os.environ.get(k) for k in ("NANOU_AGENT_API_KEY", "NANOU_DATABASE_URL",
            "NANOU_PUBLIC_DATABASE_URL", "NANOU_BROWSER_CDP_URL", "NANOU_LLM_API_KEY"))
            or any(k.startswith("NANOU_CREDENTIAL_") and v for k, v in os.environ.items())):
        raise RuntimeError("Other project/runtime credentials must be absent.")
    try:
        key = os.environ["NANOU_PAPI_SANDBOX_API_KEY"]
        secret = os.environ["NANOU_PAPI_SANDBOX_SIGNING_SECRET"]
        dsn = os.environ["NANOU_PAPI_WEBHOOK_DATABASE_URL"]
        settings = conninfo_to_dict(dsn)
        if (settings.get("dbname") != DB_NAME or settings.get("sslmode") != "verify-full"
                or not settings.get("host") or not settings.get("user")
                or settings.get("options") or settings.get("service")):
            raise ValueError("Dedicated TLS-verified database required.")
        PapiSandboxReadback(key, sandbox_shop_verified=True)
        if not re.fullmatch(r"pwhsec_[a-f0-9]{64}", secret):
            raise ValueError("Dedicated signing secret required.")
        ledger = PostgresSandboxLedger(dsn, pro_price_mga=300, initialize=False)
        from papi_qa import with_recovery
        direct = {"direct-sandbox-v1": "read_only", "direct-once-v1": "initiate"}.get(
            os.environ.get("NANOU_PAPI_DIRECT_QA"))
        receiver = create_sandbox_webhook(ledger, key, secret, sandbox_shop_verified=True, direct_qa=bool(direct))
        return with_recovery(receiver, ledger, key, direct=direct,
                             smoke=os.environ.get("NANOU_PAPI_QA_FORMS") == "hosted-qa-v1")
    except Exception:
        raise RuntimeError("Dedicated sandbox receiver initialization failed.") from None
