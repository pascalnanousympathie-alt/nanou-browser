-- Apply once as the dedicated database schema owner, never via the MCP worker.
-- Database: nanou_browser_private_workspace; separate from all billing/run-history databases.
-- Pre-create a non-owner LOGIN role named nanou_workspace_runtime separately.
BEGIN;
CREATE SCHEMA nanou_private_workspace;
REVOKE ALL ON SCHEMA nanou_private_workspace FROM PUBLIC;
CREATE TABLE nanou_private_workspace.snapshot (
    id INTEGER PRIMARY KEY CHECK (id=1),
    sealed BYTEA CHECK (sealed IS NULL OR octet_length(sealed) BETWEEN 28 AND 1048576)
);
INSERT INTO nanou_private_workspace.snapshot (id,sealed) VALUES (1,NULL);
REVOKE ALL ON TABLE nanou_private_workspace.snapshot FROM PUBLIC;
GRANT USAGE ON SCHEMA nanou_private_workspace TO nanou_workspace_runtime;
GRANT SELECT, UPDATE(sealed) ON nanou_private_workspace.snapshot TO nanou_workspace_runtime;
COMMIT;
