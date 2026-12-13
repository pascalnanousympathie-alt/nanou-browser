CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.sandbox_checkout_attempts (
    reference TEXT PRIMARY KEY REFERENCES nanou_browser_sandbox.sandbox_orders(reference),
    claimed_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.sandbox_verified_callbacks (
    reference TEXT PRIMARY KEY REFERENCES nanou_browser_sandbox.sandbox_orders(reference),
    received_at BIGINT NOT NULL
);
