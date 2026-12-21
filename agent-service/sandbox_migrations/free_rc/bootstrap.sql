-- Empty, separate Free QA database only. Run once in a single transaction.
DO $$ BEGIN IF current_database() <> 'nanou_browser_sandbox_free_rc' THEN RAISE EXCEPTION 'Wrong database'; END IF; END $$;
CREATE ROLE nanou_free_rc LOGIN NOINHERIT NOCREATEDB NOCREATEROLE CONNECTION LIMIT 4;
REVOKE ALL ON DATABASE nanou_browser_sandbox_free_rc FROM PUBLIC;
GRANT CONNECT ON DATABASE nanou_browser_sandbox_free_rc TO nanou_free_rc;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA nanou_browser_sandbox;
GRANT USAGE ON SCHEMA nanou_browser_sandbox TO nanou_free_rc;
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.accounts (
    account_id TEXT PRIMARY KEY CHECK (account_id ~ '^[0-9a-f]{64}$'),
    sandbox_pro_until BIGINT NOT NULL DEFAULT 0 CHECK (sandbox_pro_until=0)
);
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.monthly_usage (
    account_id TEXT NOT NULL REFERENCES nanou_browser_sandbox.accounts(account_id),
    month TEXT NOT NULL CHECK (month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    used BIGINT NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (account_id, month)
);
CREATE VIEW nanou_browser_sandbox.quota_admins AS SELECT NULL::text AS account_id, 0::bigint AS valid_until WHERE FALSE;
CREATE TABLE nanou_browser_sandbox.sandbox_resource_ownership (
 kind TEXT NOT NULL CHECK(kind='session'),
 resource_id TEXT NOT NULL,
 owner TEXT NOT NULL REFERENCES nanou_browser_sandbox.accounts(account_id),
 PRIMARY KEY(kind,resource_id)
);
GRANT SELECT, INSERT(account_id) ON nanou_browser_sandbox.accounts TO nanou_free_rc;
GRANT SELECT ON nanou_browser_sandbox.quota_admins TO nanou_free_rc;
GRANT SELECT, INSERT, UPDATE(used) ON nanou_browser_sandbox.monthly_usage TO nanou_free_rc;
GRANT SELECT, INSERT, DELETE ON nanou_browser_sandbox.sandbox_resource_ownership TO nanou_free_rc;
