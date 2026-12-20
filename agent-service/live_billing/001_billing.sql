-- Apply as migration owner in a dedicated, empty Nanou billing database only.
CREATE SCHEMA nanou_billing;
REVOKE ALL ON SCHEMA nanou_billing FROM PUBLIC;
CREATE TABLE nanou_billing.orders (
    reference text PRIMARY KEY CHECK (reference ~ '^NL-[a-f0-9]{32}$'),
    account text NOT NULL CHECK (account ~ '^[0-9a-f]{64}$'),
    request_key uuid NOT NULL,
    amount integer NOT NULL CHECK (amount BETWEEN 300 AND 100000000),
    days integer NOT NULL CHECK (days BETWEEN 1 AND 366),
    created_at timestamptz NOT NULL DEFAULT now(),
    binding bytea CHECK (octet_length(binding) = 32),
    payment_id uuid UNIQUE,
    method text CHECK (method IN ('MVOLA','AIRTEL_MONEY','ORANGE_MONEY','BRED')),
    paid_at timestamptz,
    closed_at timestamptz,
    signed_at timestamptz,
    UNIQUE (account, request_key),
    CHECK ((payment_id IS NULL) = (paid_at IS NULL)),
    CHECK ((method IS NULL) = (paid_at IS NULL)),
    CHECK (paid_at IS NULL OR binding IS NOT NULL)
);
CREATE UNIQUE INDEX single_open_checkout ON nanou_billing.orders(account)
    WHERE paid_at IS NULL AND closed_at IS NULL;
CREATE TABLE nanou_billing.grants (
    account text PRIMARY KEY CHECK (account ~ '^[0-9a-f]{64}$'),
    valid_until timestamptz NOT NULL
);
GRANT USAGE ON SCHEMA nanou_billing TO nanou_billing_runtime;
GRANT SELECT, INSERT, UPDATE(binding, payment_id, method, paid_at, signed_at, closed_at)
    ON nanou_billing.orders TO nanou_billing_runtime;
GRANT SELECT, INSERT, UPDATE(valid_until)
    ON nanou_billing.grants TO nanou_billing_runtime;
