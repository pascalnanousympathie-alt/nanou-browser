CREATE TABLE nanou_browser_sandbox.free_profiles (
    owner TEXT PRIMARY KEY REFERENCES nanou_browser_sandbox.accounts(account_id),
    sealed BYTEA NOT NULL CHECK (octet_length(sealed) BETWEEN 29 AND 65536),
    expires_at TIMESTAMPTZ NOT NULL
);
GRANT SELECT,INSERT,UPDATE(sealed,expires_at),DELETE ON nanou_browser_sandbox.free_profiles TO nanou_free_rc;
