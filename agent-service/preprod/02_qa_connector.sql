-- Run in one transaction after 01, only in the fixture database.
-- First provision nanou_qa_connector via the provider's restricted account
-- facility, scoped read-only to the EMPTY public schema. No password in SQL.
DO $provision$
BEGIN
    IF current_database() <> 'nanou_browser_sandbox_preprod'
       OR NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nanou_qa_connector'
               AND rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole
                                        OR rolreplication OR rolbypassrls))
       OR EXISTS (SELECT FROM pg_auth_members
                  WHERE member IN ('nanou_qa_connector'::regrole, 'nanou_preprod_profiles'::regrole))
       OR EXISTS (SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace
                      AND relkind IN ('r','p','v','m','S','f'))
    THEN
        RAISE EXCEPTION 'Expected isolated fixture database and restricted connector';
    END IF;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM nanou_qa_connector;
    REVOKE USAGE ON SCHEMA public FROM nanou_qa_connector;
    ALTER ROLE nanou_qa_connector NOINHERIT CONNECTION LIMIT 4;
    ALTER ROLE nanou_preprod_profiles NOLOGIN;
    GRANT CONNECT ON DATABASE nanou_browser_sandbox_preprod TO nanou_qa_connector;
    -- NOINHERIT is already in effect when this fresh membership is added.
    GRANT nanou_preprod_profiles TO nanou_qa_connector;
    IF pg_has_role('nanou_qa_connector','nanou_preprod_profiles','USAGE') THEN
        RAISE EXCEPTION 'Unexpected inherited profile privileges';
    END IF;
END $provision$;
