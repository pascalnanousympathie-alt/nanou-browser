CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.quota_admins (
    email TEXT PRIMARY KEY CHECK (length(email) BETWEEN 3 AND 254 AND email=lower(email)),
    account_id TEXT UNIQUE REFERENCES nanou_browser_sandbox.accounts(account_id),
    valid_until BIGINT NOT NULL DEFAULT 0 CHECK (valid_until >= 0),
    CHECK (account_id IS NOT NULL OR valid_until=0)
);
REVOKE ALL ON TABLE nanou_browser_sandbox.quota_admins FROM PUBLIC;
