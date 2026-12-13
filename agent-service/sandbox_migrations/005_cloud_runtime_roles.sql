-- API-managed login roles must be created as read_only on this EMPTY schema.
-- Never request an API-managed admin role or grant app table access.
CREATE SCHEMA IF NOT EXISTS nanou_gateway_login_scope;
REVOKE ALL ON SCHEMA nanou_gateway_login_scope FROM PUBLIC;
DO $$
DECLARE
    r RECORD;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='nanou_gateway_login_scope') THEN
        RAISE EXCEPTION 'Credential scope schema must stay empty';
    END IF;
    FOR r IN SELECT rolname,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls
             FROM pg_roles WHERE rolname IN ('nanou_cloud_gateway_runtime','nanou_cloud_budget_publisher')
    LOOP
        IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls
            OR pg_has_role(r.rolname,current_user,'MEMBER') THEN
            RAISE EXCEPTION 'Runtime role is privileged';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neon_superuser') AND
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neon_superuser'
                   AND pg_has_role(r.rolname,oid,'MEMBER')) THEN
            RAISE EXCEPTION 'Runtime role is a Neon administrator';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname='nanou_browser_sandbox' AND c.relkind IN ('r','p','v','m','f')
                   AND (has_table_privilege(r.rolname,c.oid,'SELECT')
                        OR has_table_privilege(r.rolname,c.oid,'INSERT')
                        OR has_table_privilege(r.rolname,c.oid,'UPDATE')
                        OR has_table_privilege(r.rolname,c.oid,'DELETE'))) THEN
            RAISE EXCEPTION 'Runtime role can access application tables directly';
        END IF;
        EXECUTE format('GRANT USAGE ON SCHEMA nanou_browser_sandbox TO %I',r.rolname);
        IF r.rolname='nanou_cloud_gateway_runtime' THEN
            GRANT EXECUTE ON FUNCTION nanou_browser_sandbox.reserve_cloud_budgeted_attempt(TEXT,TEXT,UUID,TEXT,UUID)
                TO nanou_cloud_gateway_runtime;
        ELSE
            GRANT EXECUTE ON FUNCTION nanou_browser_sandbox.publish_cloud_budget_snapshot(TEXT,TEXT,TIMESTAMPTZ,TIMESTAMPTZ,BIGINT,NUMERIC,BIGINT)
                TO nanou_cloud_budget_publisher;
        END IF;
        IF has_function_privilege(r.rolname,'nanou_browser_sandbox.reserve_cloud_attempt(text,uuid,text,uuid)','EXECUTE')
            OR (r.rolname='nanou_cloud_gateway_runtime' AND
                has_function_privilege(r.rolname,'nanou_browser_sandbox.publish_cloud_budget_snapshot(text,text,timestamptz,timestamptz,bigint,numeric,bigint)','EXECUTE'))
            OR (r.rolname='nanou_cloud_budget_publisher' AND
                has_function_privilege(r.rolname,'nanou_browser_sandbox.reserve_cloud_budgeted_attempt(text,text,uuid,text,uuid)','EXECUTE')) THEN
            RAISE EXCEPTION 'Runtime role privilege separation failed';
        END IF;
    END LOOP;
END;
$$;
