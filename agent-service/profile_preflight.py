"""Owner-local, read-only PostgreSQL profile preflight. Never print secrets.

This is not an MCP tool, a provisioner, or authorization to enable profiles.
"""
from __future__ import annotations

import argparse
import json
import os


def _load_config(env):
    from private_profile_store import PostgresProfileStore, parse_key
    return PostgresProfileStore(env.get("NANOU_PRIVATE_PROFILE_DATABASE_URL", ""),
                                parse_key(env.get("NANOU_PRIVATE_PROFILE_ENCRYPTION_KEY", "")),
                                env.get("NANOU_PRIVATE_PROFILE_OWNER_ID", ""),
                                env.get("NANOU_PRIVATE_PROFILE_ORIGIN", ""))


def _connect(dsn):
    import psycopg
    return psycopg.connect(dsn, connect_timeout=8, application_name="nanou-profile-preflight")


def inspect_profile(env, *, connect=False, load_config=_load_config, connector=_connect):
    report = {"feature_enabled": env.get("NANOU_PRIVATE_PROFILE_ENABLED") == "true",
              "configuration": "not_checked", "tls": "not_checked",
              "runtime_role": "not_checked", "snapshot_slot": "not_checked",
              "network_egress": "not_verified", "owner_consent_ui": "not_verified",
              "activation_ready": False}
    stage = "configuration"
    try:
        store = load_config(env)
        report[stage] = "pass"
        if not connect:
            return report, 0
        stage = "tls"
        with connector(store.dsn) as conn:
            if not conn.pgconn.ssl_in_use:
                raise ValueError("TLS required")
            report[stage] = "pass"
            stage = "runtime_role"
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '8s'")
            store.verify_identity(conn)
            report[stage] = "pass"
            stage = "snapshot_slot"
            if conn.execute("SELECT id FROM nanou_private_profiles.snapshot WHERE id=1").fetchone() != (1,):
                raise ValueError("Missing slot")
        report[stage] = "pass"
        return report, 0
    except Exception:
        # Never output exception text: drivers can include DSNs or identifiers.
        report[stage] = "fail"
        return report, 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connect", action="store_true", help="Also check TLS, role and slot using a read-only transaction")
    args = parser.parse_args(argv)
    report, code = inspect_profile(os.environ, connect=args.connect)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
