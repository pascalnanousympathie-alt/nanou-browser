-- Synthetic sandbox only. Attempt counts are not provider usage guarantees.
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.cloud_daily_usage (
    day DATE NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('ai','browser','workflow','workflow_status')),
    used INTEGER NOT NULL CHECK(used>=0),
    PRIMARY KEY(day,operation)
);
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.cloud_reservations (
    account_id TEXT NOT NULL REFERENCES nanou_browser_sandbox.accounts(account_id),
    request_id UUID NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('ai','browser','workflow','workflow_status')),
    day DATE NOT NULL,
    PRIMARY KEY(account_id,request_id)
);
CREATE INDEX IF NOT EXISTS cloud_reservations_day ON nanou_browser_sandbox.cloud_reservations(day,operation,account_id);
CREATE OR REPLACE FUNCTION nanou_browser_sandbox.reserve_cloud_attempt(
    p_account TEXT, p_request UUID, p_operation TEXT, p_target UUID DEFAULT NULL
) RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nanou_browser_sandbox, pg_temp
AS $$
DECLARE
    today DATE := (statement_timestamp() AT TIME ZONE 'UTC')::date;
    month_key TEXT := to_char(statement_timestamp() AT TIME ZONE 'UTC','YYYY-MM');
    now_epoch BIGINT := floor(extract(epoch FROM statement_timestamp()))::bigint;
    cap INTEGER;
    per_account INTEGER;
    used_count INTEGER;
    monthly_count BIGINT;
    pro_until BIGINT;
BEGIN
    IF p_account IS NULL OR p_account !~ '^[0-9a-f]{64}$'
       OR p_request IS NULL OR p_operation IS NULL THEN
        RETURN 'invalid';
    END IF;
    CASE p_operation
        WHEN 'ai' THEN cap := 20; per_account := 3;
        WHEN 'browser' THEN cap := 2; per_account := 1;
        WHEN 'workflow' THEN cap := 10; per_account := 2;
        WHEN 'workflow_status' THEN cap := 50; per_account := 10;
        ELSE RETURN 'invalid';
    END CASE;
    IF (p_operation='workflow_status') <> (p_target IS NOT NULL) THEN
        RETURN 'invalid';
    END IF;
    PERFORM pg_advisory_xact_lock(7610442019861631);
    IF EXISTS (SELECT 1 FROM cloud_reservations
               WHERE account_id=p_account AND request_id=p_request) THEN
        RETURN 'duplicate';
    END IF;
    IF p_operation='workflow_status' AND NOT EXISTS (
        SELECT 1 FROM cloud_reservations WHERE account_id=p_account
        AND request_id=p_target AND operation='workflow' AND day>=today-3
    ) THEN
        RETURN 'unavailable';
    END IF;
    SELECT COALESCE((SELECT used FROM cloud_daily_usage
        WHERE day=today AND operation=p_operation),0) INTO used_count;
    IF used_count>=cap OR
       (SELECT count(*) FROM cloud_reservations
        WHERE day=today AND operation=p_operation AND account_id=p_account)>=per_account THEN
        RETURN 'quota';
    END IF;
    SELECT COALESCE((SELECT used FROM monthly_usage
        WHERE account_id=p_account AND month=month_key),0),
        COALESCE((SELECT sandbox_pro_until FROM accounts WHERE account_id=p_account),0)
        INTO monthly_count,pro_until;
    IF pro_until<=now_epoch AND monthly_count>=1000 THEN
        RETURN 'quota';
    END IF;
    INSERT INTO accounts(account_id) VALUES(p_account) ON CONFLICT DO NOTHING;
    INSERT INTO monthly_usage(account_id,month,used) VALUES(p_account,month_key,1)
        ON CONFLICT(account_id,month) DO UPDATE SET used=monthly_usage.used+1;
    INSERT INTO cloud_daily_usage(day,operation,used) VALUES(today,p_operation,1)
        ON CONFLICT(day,operation) DO UPDATE SET used=cloud_daily_usage.used+1;
    INSERT INTO cloud_reservations(account_id,request_id,operation,day)
        VALUES(p_account,p_request,p_operation,today);
    RETURN 'reserved';
END;
$$;
-- Only a dedicated least-privilege runtime role may later be granted EXECUTE.
REVOKE ALL ON FUNCTION nanou_browser_sandbox.reserve_cloud_attempt(TEXT,UUID,TEXT,UUID) FROM PUBLIC;
