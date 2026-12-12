CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.accounts (
    account_id TEXT PRIMARY KEY CHECK (account_id ~ '^[0-9a-f]{64}$'),
    sandbox_pro_until BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.monthly_usage (
    account_id TEXT NOT NULL REFERENCES nanou_browser_sandbox.accounts(account_id),
    month TEXT NOT NULL CHECK (month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    used BIGINT NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (account_id, month)
);
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.sandbox_orders (
    reference TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES nanou_browser_sandbox.accounts(account_id),
    request_key TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('MVOLA','ORANGE_MONEY','AIRTEL_MONEY','BRED')),
    amount_mga BIGINT NOT NULL CHECK (amount_mga BETWEEN 300 AND 100000000),
    created_at BIGINT NOT NULL,
    notification_digest TEXT,
    payment_reference TEXT UNIQUE,
    settled_at BIGINT,
    UNIQUE(account_id, request_key),
    CHECK ((payment_reference IS NULL) = (settled_at IS NULL))
);
