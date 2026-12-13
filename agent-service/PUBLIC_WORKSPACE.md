# Public sandbox virtual workspace and file transfers

Development-only, opt-in module. This is NOT direct filesystem access, a
browser upload/download integration, a public deployment or a replacement
for the existing owner-local workspace companion. No owner directories,
host shell, real customer files, live account, merchant or production
service are accessed.

## Storage and access model

SandboxWorkspace stores bounded file bytes and metadata in a dedicated
sandbox database (SQLite or the established PostgreSQL sandbox). Each
record is keyed by the verified account and a logical relative path.
Paths never resolve against an operating-system directory: no symlink,
hardlink, absolute path, drive letter, hidden path, traversal or device
filesystem operation is involved. An allowlist limits extensions; common
secret-bearing filenames and recognizable secret patterns in UTF-8 text
are rejected. Pattern matching cannot guarantee the absence of secrets;
use only synthetic test data. Stored file contents are not encrypted by
this module. It is not appropriate for actual confidential files.

Human access uses the separate HumanSessions cookie and exact HTTPS
origin already established by the synthetic console. The optional file
page provides a bounded multipart upload, an attachment-only download,
a temporary model grant, revocation and explicitly confirmed removal
of a saved synthetic file with the current revision. The submitted
client filename is not trusted: a separately validated logical path
is required. No upload overwrites an existing file. Request size, field
count, file count and parser part limits are enforced; the server returns
generic errors instead of submitted data or database details. The existing
CSRF form tokens are single-use. A rejected submission may require a
fresh page.

The model has no workspace access by default. The independent human
must explicitly approve a five-minute read/write grant covering the
entire synthetic workspace. Uploaded files revoke any active grant before
becoming visible; confirmed removal also revokes it. Model calls cannot
issue grants or use human transfer routes. An existing grant is time-
limited and can be revoked explicitly; independent human authentication
logout integration and immediate grant revocation on provider logout
remain future work. No model-facing delete operation exists.

## Tools and limits

The optional workspace parameter on create_public_mcp_app registers
exactly eight additional tools in this separate public-sandbox factory:

- file_list: list logical files and metadata.
- file_info: get size, digest and revision.
- file_read: read an approved UTF-8 file, up to 8,000 characters per
  response with a continuation offset.
- file_create: create a new UTF-8 text/code file.
- file_write: replace text/code only if the current revision matches.
- file_copy: copy approved text/code to a new, nonconflicting path.
- file_move: move approved text/code with revision checking and no overwrite.
- file_search: literal text search, at most 20 bounded matches.

A successful workspace tool call costs one sandbox credit. Authorization,
reservation and the file operation occur in the same database transaction;
rejected operations roll back the reservation. Human import/export and
grant management remain available even when model credits are exhausted.
New revisions are generated on each write/move and creation; concurrent
edits using an obsolete revision fail. No file can coexist with a logical
directory of the same path. The backend uses the existing serialized
sandbox transactions, not a production-scale storage or metering engine.

Initial limits: 256 KiB per stored file, 16 KiB per model text write,
32 files and 2 MiB per account, 512 files and 32 MiB across the dedicated
sandbox database. Binary allowlisted files are inert opaque bytes for human
transfer only; they are not parsed, rendered, opened, executed, extracted
or exposed as model-readable content. Their metadata is visible to the
model while a human grant is active. File extensions are not proof of
content safety. Download is application/octet-stream with attachment and
no-sniff headers. There is no malware scan, archive extraction, external
URL ingestion, or real browser file-picker integration.

## Activation and remaining gates

Pass the same SandboxWorkspace instance to both explicitly composed
sandbox factories; it must use the same ledger instance as the runtime.
The optional HTTP routes are /human/files, /human/files/upload and
/human/files/action on the separately authenticated human origin.
The default entrypoint does not enable this module; existing owner
source inventory and installed preview are unchanged. The optional
sandbox factory has 16 tools (8 browser + 8 workspace). Do not count
them as live plugin capabilities or as real host filesystem access.

Before wider use: independent human provider and logout integration,
persistent secure hosting, per-user storage/egress and request rate
limits, encryption/retention policy, malware scanning, review of grants
and all endpoints, production-grade storage and database pooling. A
browser upload/download bridge additionally requires the isolated Chromium
worker, explicit user approval for each external file transfer, a bounded
staging area and real E2E. Cloud compute, shell, archive handling, and
owner-local project write permissions remain independent launch gates.

## Recorded validation (2026-12-12)

- Targeted SQLite, dedicated PostgreSQL, HTTP/MCP and billing regression:
  48 passed, one existing Starlette/httpx deprecation warning.
- The initial HTTP test failure was a false positive from a filename also
  present in the upload placeholder. The corrected test checks the actual
  listing and confirms the removed synthetic row cannot be downloaded.
- Full Debian Python regression: 254 passed, 16 skipped, zero failures.
  Six new dedicated PostgreSQL workspace tests were run separately in the
  targeted suite and passed. Three existing PostgreSQL ledger tests also
  passed there. The other seven existing PostgreSQL-only tests were not
  rerun in this delivery.
- Existing JavaScript MCP panel: one passed, zero failures.
- The private local PostgreSQL test cluster was stopped and verified.
  Syntax and staged diff checks passed; targeted secret/unrelated-project
  pattern scan found no match. This is not a comprehensive security audit.
- No actual Chromium file-picker transfer, real customer files, hosted
  endpoint, payment, production deployment or owner preview modification.

## Optional job integration

See PUBLIC_JOBS.md. A new grant generation is issued on every human grant;
revocation, successful upload and removal invalidate the generation.
The optional static job scheduler is bound to that original generation
and exact file revisions. It can write a new Markdown/JSON validation
report without overwrite through the existing virtual workspace. No
host paths, shell, browser file picker or new hosted endpoint are enabled.
