-- Trusted, out-of-band control-plane observations only. No runtime write
-- privilege and no account or plan inference from an empty entitlement list.
CREATE TABLE IF NOT EXISTS nanou_browser_sandbox.cloud_budget_snapshot (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    cf_account_tag TEXT NOT NULL CHECK (cf_account_tag ~ '^[0-9a-f]{32}$'),
    plan TEXT NOT NULL CHECK (plan = 'free'),
    plan_source TEXT NOT NULL CHECK (plan_source IN ('verified_dashboard','verified_entitlement')),
    plan_verified_at TIMESTAMPTZ NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    utc_day DATE NOT NULL,
    workers_requests BIGINT NOT NULL CHECK (workers_requests >= 0),
    ai_neurons NUMERIC NOT NULL CHECK (ai_neurons >= 0 AND ai_neurons < 1000000000),
    browser_ms BIGINT NOT NULL CHECK (browser_ms >= 0),
    CHECK (plan_verified_at <= observed_at),
    CHECK (utc_day = (observed_at AT TIME ZONE 'UTC')::date)
);
REVOKE ALL ON TABLE nanou_browser_sandbox.cloud_budget_snapshot FROM PUBLIC;

CREATE OR REPLACE FUNCTION nanou_browser_sandbox.reserve_cloud_budgeted_attempt(
    p_cf_account TEXT, p_account TEXT, p_request UUID, p_operation TEXT, p_target UUID DEFAULT NULL
) RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nanou_browser_sandbox, pg_temp
AS $$
DECLARE
    current_time_utc TIMESTAMPTZ := statement_timestamp();
    snapshot nanou_browser_sandbox.cloud_budget_snapshot%ROWTYPE;
BEGIN
    IF p_cf_account IS NULL OR p_cf_account !~ '^[0-9a-f]{32}$' THEN
        RETURN 'unavailable';
    END IF;
    -- Same lock as the original per-user/global credit reservation. A
    -- control-plane refresh should use this lock in its transaction too.
    PERFORM pg_advisory_xact_lock(7610442019861631);
    SELECT * INTO snapshot FROM nanou_browser_sandbox.cloud_budget_snapshot
      WHERE singleton AND cf_account_tag=p_cf_account;
    IF NOT FOUND OR snapshot.plan <> 'free'
       OR snapshot.plan_verified_at < current_time_utc - interval '24 hours'
       OR snapshot.observed_at < current_time_utc - interval '15 minutes'
       OR snapshot.observed_at > current_time_utc
       OR snapshot.utc_day <> (current_time_utc AT TIME ZONE 'UTC')::date THEN
        RETURN 'budget_unverified';
    END IF;
    -- Conservative account-wide telemetry guard, not a dollar limit.
    -- The provider's Free hard limits and local attempt caps remain separate.
    IF snapshot.workers_requests >= 80000
       OR (p_operation='ai' AND snapshot.ai_neurons >= 8000)
       OR (p_operation='browser' AND snapshot.browser_ms >= 480000) THEN
        RETURN 'quota';
    END IF;
    RETURN nanou_browser_sandbox.reserve_cloud_attempt(p_account,p_request,p_operation,p_target);
END;
$$;
REVOKE ALL ON FUNCTION nanou_browser_sandbox.reserve_cloud_budgeted_attempt(TEXT,TEXT,UUID,TEXT,UUID) FROM PUBLIC;
-- Switch only the existing dedicated gateway role, if already provisioned.
-- No other role or table privileges are changed.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nanou_cloud_gateway') THEN
        REVOKE EXECUTE ON FUNCTION nanou_browser_sandbox.reserve_cloud_attempt(TEXT,UUID,TEXT,UUID) FROM nanou_cloud_gateway;
        GRANT EXECUTE ON FUNCTION nanou_browser_sandbox.reserve_cloud_budgeted_attempt(TEXT,TEXT,UUID,TEXT,UUID) TO nanou_cloud_gateway;
    END IF;
END;
$$;
