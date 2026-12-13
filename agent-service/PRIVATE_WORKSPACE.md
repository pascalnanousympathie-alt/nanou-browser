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
