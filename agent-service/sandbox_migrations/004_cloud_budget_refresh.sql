-- Preserve the provenance of a user-supplied Agent Lee observation.
-- This is an attestation, not a public API proof or a billing guarantee.
ALTER TABLE nanou_browser_sandbox.cloud_budget_snapshot
    DROP CONSTRAINT cloud_budget_snapshot_plan_source_check,
    ADD CONSTRAINT cloud_budget_snapshot_plan_source_check
        CHECK (plan_source IN ('verified_dashboard','verified_entitlement','agent_lee_attested'));

CREATE OR REPLACE FUNCTION nanou_browser_sandbox.publish_cloud_budget_snapshot(
    p_cf_account TEXT, p_plan_source TEXT, p_plan_verified_at TIMESTAMPTZ,
    p_observed_at TIMESTAMPTZ, p_workers_requests BIGINT,
    p_ai_neurons NUMERIC, p_browser_ms BIGINT
) RETURNS TEXT
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, nanou_browser_sandbox, pg_temp
AS $$
DECLARE
    t TIMESTAMPTZ := statement_timestamp();
    d DATE := (t AT TIME ZONE 'UTC')::date;
    old_snapshot nanou_browser_sandbox.cloud_budget_snapshot%ROWTYPE;
BEGIN
    IF p_cf_account IS NULL OR p_cf_account !~ '^[0-9a-f]{32}$'
        OR p_plan_source IS NULL OR p_plan_source NOT IN
            ('verified_dashboard','verified_entitlement','agent_lee_attested')
        OR p_plan_verified_at IS NULL OR p_observed_at IS NULL
        OR p_plan_verified_at > p_observed_at OR p_observed_at > t
        OR p_plan_verified_at < t - interval '24 hours'
        OR p_observed_at < t - interval '5 minutes'
        OR (p_observed_at AT TIME ZONE 'UTC')::date <> d
        OR p_workers_requests IS NULL OR p_workers_requests < 0
        OR p_ai_neurons IS NULL OR p_ai_neurons < 0 OR p_ai_neurons >= 1000000000
        OR p_browser_ms IS NULL OR p_browser_ms < 0 THEN
        RETURN 'invalid_or_stale';
    END IF;
    PERFORM pg_advisory_xact_lock(7610442019861631);
    SELECT * INTO old_snapshot FROM nanou_browser_sandbox.cloud_budget_snapshot
        WHERE singleton;
    IF FOUND AND (old_snapshot.cf_account_tag <> p_cf_account
        OR old_snapshot.plan_verified_at > p_plan_verified_at
        OR old_snapshot.observed_at >= p_observed_at) THEN
        RETURN 'out_of_order_or_wrong_account';
    END IF;
    INSERT INTO nanou_browser_sandbox.cloud_budget_snapshot AS existing (
        singleton,cf_account_tag,plan,plan_source,plan_verified_at,
        observed_at,utc_day,workers_requests,ai_neurons,browser_ms
    ) VALUES (TRUE,p_cf_account,'free',p_plan_source,p_plan_verified_at,
        p_observed_at,d,p_workers_requests,p_ai_neurons,p_browser_ms)
    ON CONFLICT(singleton) DO UPDATE SET
        plan_source=excluded.plan_source,
        plan_verified_at=excluded.plan_verified_at,
        observed_at=excluded.observed_at,
        workers_requests=CASE WHEN existing.utc_day=excluded.utc_day
            THEN greatest(existing.workers_requests,excluded.workers_requests)
            ELSE excluded.workers_requests END,
        ai_neurons=CASE WHEN existing.utc_day=excluded.utc_day
            THEN greatest(existing.ai_neurons,excluded.ai_neurons)
            ELSE excluded.ai_neurons END,
        browser_ms=CASE WHEN existing.utc_day=excluded.utc_day
            THEN greatest(existing.browser_ms,excluded.browser_ms)
            ELSE excluded.browser_ms END,
        utc_day=excluded.utc_day;
    RETURN 'published';
END;
$$;
REVOKE ALL ON FUNCTION nanou_browser_sandbox.publish_cloud_budget_snapshot(TEXT,TEXT,TIMESTAMPTZ,TIMESTAMPTZ,BIGINT,NUMERIC,BIGINT) FROM PUBLIC;
