# Private generated-text workspace

This is a separate development-only single-owner logical workspace for
generated text/code, adapted from the existing reviewed SandboxWorkspace
validation rules without importing commercial, public OAuth or billing code.
The installed owner service and Interactive Preview are unchanged.

Eight additional MCP tools: file_list, file_info, file_read, file_create,
file_write, file_copy, file_move, file_search. Total candidate definitions:
40 (32 browser + 8 files). Disabled by default; only the private service
operator may explicitly set NANOU_PRIVATE_WORKSPACE_ENABLED=true.
All calls remain behind the existing owner MCP authentication. The flag
does not change OAuth expiry, API key permissions, merchant configuration,
or public publication. It is not a route for importing user files.

No actual operating-system file paths, shell, external URLs, browser
upload/download, archive extraction, binary content, customer data, or
secrets. Logical paths and allowlisted text extensions; no absolute,
hidden, sensitive, traversal, drive or directory-conflicting names.
Recognizable secret patterns rejected on write, but that is not complete
secret detection. Use generated non-confidential content only.

Limits: 16 KiB per generated UTF-8 file, 32 files / 512 KiB total,
8000 characters per read, 20 literal search matches. Writes, copies
and moves require exact revision IDs; no overwrite on destination,
no MCP deletion. SHA-256 metadata, lock-protected checks and mutations.
Volatile process memory, lost on restart; do not describe as durable
storage. No paid hosting or new dependency. The separate durable encrypted
workspace, human import/export, document formats, code execution and
multi-user architecture require further design and validation.

Validation: targeted synthetic tests plus the actual private MCP/Chromium
CI integration, full regression, panel and image packaging gates. Only
mark PASS from the exact commit's actual completed jobs.

## Dedicated durable mode (candidate)

The original volatile mode remains the default and is not silently selected
when durable configuration is invalid. For encrypted PostgreSQL mode the
operator must explicitly set NANOU_PRIVATE_WORKSPACE_ENABLED=true,
NANOU_PRIVATE_WORKSPACE_STORAGE=postgres, a separate
NANOU_PRIVATE_WORKSPACE_DATABASE_URL (database nanou_browser_private_workspace,
role nanou_workspace_runtime, sslmode=verify-full), and a separately generated
32-byte random key encoded as canonical URL-safe base64 in
NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY. Never reuse the Papi, public sandbox
or run-history database, role or encryption key. No credentials in source.

Apply private_migrations/001_workspace.sql once as a distinct schema owner.
The runtime can only SELECT and UPDATE(sealed), not create or delete schema
objects or mutate the singleton id. The whole bounded logical workspace
snapshot (including paths and metadata) is authenticated-encrypted using
AES-256-GCM with a fresh nonce for each write. Row lock plus exact revisions
serializes concurrent mutations across processes. An invalid key, corrupt
snapshot, missing migration, invalid role or unavailable database fails closed.
MCP calls offload blocking database work from the event loop. The key must be
backed up securely outside the DB and managed by the owner; no rotation API.
The independent CI uses an ephemeral local PostgreSQL cluster for storage,
role and concurrency tests, not as proof of hosted TLS or long-term backup.
Hosted database provisioning, key custody, restoration drills, actual
private deployment and connector validation remain separate gates. No new
cloud resource or live credential has been created by this commit.

## Generated-file analysis (development candidate)
Four read-only MCP tools: file_text_stats, file_diff, file_csv_profile,
file_json_profile. All use the existing owner-only opt-in logical text
workspace, path rules, byte limits and optional encrypted storage. Diff
compares two current revision IDs and returns at most 8000 characters
across 512 lines per input. CSV profiles at most 512 records and 128
columns with explicit comma/semicolon/tab delimiter; counts include the
first record and do not infer headers or evaluate formulas. JSON reports
value-type counts and depth (max 64), rejects duplicate keys and non-finite
numbers, never returns document values. No binary import, host files,
external URLs, deletion, shell or new permissions. Candidate inventory 54
source definitions; installed ChatGPT inventory and hosted availability
remain separate. Final integration qualification pending.
