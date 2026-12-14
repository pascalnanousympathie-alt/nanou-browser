-- Dedicated private profile database, apply as schema owner.
-- Pre-create restricted LOGIN role nanou_profile_runtime separately.
BEGIN;
CREATE SCHEMA nanou_private_profiles;
REVOKE ALL ON SCHEMA nanou_private_profiles FROM PUBLIC;
CREATE TABLE nanou_private_profiles.snapshot (
    id INTEGER PRIMARY KEY CHECK (id=1),
    sealed BYTEA CHECK (sealed IS NULL OR octet_length(sealed) BETWEEN 28 AND 266240)
);
INSERT INTO nanou_private_profiles.snapshot (id,sealed) VALUES (1,NULL);
REVOKE ALL ON TABLE nanou_private_profiles.snapshot FROM PUBLIC;
GRANT USAGE ON SCHEMA nanou_private_profiles TO nanou_profile_runtime;
GRANT SELECT, UPDATE(sealed) ON nanou_private_profiles.snapshot TO nanou_profile_runtime;
COMMIT;
