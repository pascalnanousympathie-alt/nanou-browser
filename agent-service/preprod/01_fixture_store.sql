-- Run once as administrator in the empty isolated QA database, in a transaction.
-- No credential is generated here. Provision it through the database dashboard.
DO $preflight$
BEGIN
  IF current_database() <> 'nanou_browser_sandbox_preprod' THEN
    RAISE EXCEPTION 'Dedicated preproduction database required';
  END IF;
END $preflight$;

CREATE ROLE nanou_preprod_profiles LOGIN NOINHERIT NOSUPERUSER NOCREATEDB
  NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 4;
REVOKE ALL ON DATABASE nanou_browser_sandbox_preprod FROM PUBLIC;
GRANT CONNECT ON DATABASE nanou_browser_sandbox_preprod TO nanou_preprod_profiles;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA preview_profiles;
REVOKE ALL ON SCHEMA preview_profiles FROM PUBLIC;
GRANT USAGE ON SCHEMA preview_profiles TO nanou_preprod_profiles;
CREATE TABLE preview_profiles.accounts (
  account_id text PRIMARY KEY CHECK (account_id ~ '^[0-9a-f]{64}$')
);
CREATE TABLE preview_profiles.sandbox_encrypted_profiles (
  owner_id text NOT NULL REFERENCES preview_profiles.accounts(account_id),
  profile_id text NOT NULL,
  origin text NOT NULL CHECK (origin='https://example.org'),
  expires_at bigint NOT NULL,
  key_id text NOT NULL,
  nonce bytea NOT NULL CHECK (length(nonce)=12),
  ciphertext bytea NOT NULL CHECK (length(ciphertext) BETWEEN 16 AND 262160),
  PRIMARY KEY(owner_id,profile_id)
);
REVOKE ALL ON ALL TABLES IN SCHEMA preview_profiles FROM PUBLIC;
GRANT SELECT, INSERT ON preview_profiles.accounts TO nanou_preprod_profiles;
GRANT SELECT, INSERT, DELETE ON preview_profiles.sandbox_encrypted_profiles TO nanou_preprod_profiles;
GRANT UPDATE(key_id,nonce,ciphertext) ON preview_profiles.sandbox_encrypted_profiles TO nanou_preprod_profiles;
ALTER TABLE preview_profiles.accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE preview_profiles.accounts FORCE ROW LEVEL SECURITY;
ALTER TABLE preview_profiles.sandbox_encrypted_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE preview_profiles.sandbox_encrypted_profiles FORCE ROW LEVEL SECURITY;
CREATE POLICY account_boundary ON preview_profiles.accounts FOR ALL TO nanou_preprod_profiles
 USING (account_id = current_setting('nanou.verified_account',true))
 WITH CHECK (account_id = current_setting('nanou.verified_account',true));
CREATE POLICY profile_boundary ON preview_profiles.sandbox_encrypted_profiles FOR ALL TO nanou_preprod_profiles
 USING (owner_id = current_setting('nanou.verified_account',true))
 WITH CHECK (owner_id = current_setting('nanou.verified_account',true));
