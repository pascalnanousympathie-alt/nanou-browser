# Durable static-check jobs and report export

Development-only, optional public sandbox composition. No deployment,
production change, actual browser login, shell, arbitrary user-code execution,
model-provider call, or payment is enabled.

## Scope

StaticJobManager operates on the same SandboxWorkspace and dedicated
SQLite/PostgreSQL ledger as the optional public MCP factory. It accepts
one to eight distinct logical text paths with exact revision UUIDs. It
never resolves these paths in a host filesystem. The fixed checks are:

- Python: AST parsing of bounded UTF-8 source. This is not full compiler
  semantic validation, lint, typecheck, runtime tests or execution.
- JSON: parsing with duplicate-key and nonstandard constant rejection.
- Other allowlisted text: bounded character/line counts, not a parser
  or a test of application correctness.

No imports of workspace source, subprocesses, eval, exec, shell, external
network or arbitrary commands are permitted. User source and raw exception
messages are not persisted in checkpoints or returned by these tools.
The runtime retains validated logical paths, revision IDs and bounded
diagnostics only. The workspace remains synthetic-only and not suitable
for confidential files.

## Durable state and authorization

A new job is planned, then explicitly queued using agent_resume. Each
successful worker tick is one read-only static check, with its quota
reservation and checkpoint committed in the same database transaction.
A failed static validation also spends one credit and records a bounded
diagnostic, and the remaining authorized checks continue. No credit is
spent for planning, status, pause, cancel or rejected work.

The durable plan is bound to the verified OAuth account, exact file
revisions, a human workspace grant generation, and a fixed deadline.
Each new independent human grant creates a new random generation.
Revocation, successful human upload and removal invalidate that
generation. Older pre-migration workspace grants cannot start jobs until
the human grants again. The scheduler rechecks the original generation,
active grant, file revision, deadline and available credits before each
step. Regranting never revives a previous authorization. Checkpoints and
reports require the original active grant; job status/history expose only
job metadata even after the grant ends. An already committed step cannot
be undone by a later cancellation or revocation.

States: planned, queued, paused, completed, failed, cancelled, expired,
blocked. Resume preserves completed steps; cancelled/expired/blocked/
failed/completed jobs are terminal. A new plan is required after changing
source or authorization. The plan request UUID is idempotent only for
the same account, original generation and exact file list.

The application-lifetime worker polls the dedicated database. The
existing transaction serialization protects selection, checkpoint,
cancellation and metering even if two workers race. A crash before commit
can repeat a pure static check, not an external side effect; after commit,
the next step is selected. A reopened application may continue queued
checks only before their original grant/deadline expires. Paused work
requires explicit resume. The scheduler stops after three consecutive
transaction failures with a generic error log; there is no claim of an
unbounded self-healing agent. A reviewed worker restart is needed after
such a halt. Graceful application shutdown waits for the current
transaction rather than cancelling its background thread mid-operation.

Sandbox limits: 16 KiB of source per check, eight checks per job, one
active job per account, 180-second maximum deadline (also bounded by the
original grant expiry), 24 retained jobs per account, 256 globally.
Terminal history older than seven days is pruned in the dedicated
synthetic job table. Existing coarse transaction locking is not a
production concurrency or resource-isolation architecture.

## New optional MCP tools

- agent_plan: plan checks of exact file revisions, with request UUID.
- agent_resume: queue a planned/paused job.
- agent_pause: pause between atomic steps.
- agent_cancel: cancel the account's own job.
- agent_progress: inspect state/deadline/committed step count.
- agent_history: list the account's bounded job history.
- agent_checkpoint: inspect authorized committed diagnostics.
- artifact_export: write an authorized completed/failed report as a
  new .md or .json virtual file. It costs one credit, uses the same
  transaction as file creation, and refuses overwrite or other formats.
  The existing human attachment-download route can retrieve this file.

Pass the same workspace and its StaticJobManager to create_public_mcp_app.
The optional composition has 24 tools: eight browser, eight workspace,
seven job controls and one report export. The default public-sandbox
entrypoint remains eight browser tools. The owner source and existing
installed preview are not changed or deployed by this addition.

## Outstanding isolation and product gates

The actual cloud-computer, terminal, Python/JavaScript execution, build,
runtime tests and real Git operations require a reviewed dedicated
execution worker with enforced process/filesystem/network isolation,
CPU/RAM/time/output budgets, tenant-scoped staging and cleanup. Do not
execute user programs on the API host or use the existing owner shell.
The connected Android environment lacks Docker/Podman/bubblewrap/runsc
and its user-namespace probe previously failed with Invalid argument;
neither Wasmtime nor Wasmer is installed. These are capability findings,
not evidence of a particular hosting provider's availability.

Arbitrary LLM-directed agents, connector invocation, real document/PDF/
spreadsheet/presentation generation, external browser transfers, real
human identity integration, public OAuth provider, payment and listing
are still separate launch gates. Markdown/JSON validation reports are
implemented; the other artifact formats are not. No new paid dependency
or hosted worker has been provisioned.

## Initial test evidence

- First Debian targeted job/transport/workspace suite: 13 passed,
  12 PostgreSQL-only cases skipped, no failures (before report export).
- Final targeted Termux pure job suite: 8 passed, 7 PostgreSQL-only
  cases skipped, no failures. This includes report export and the
  bounded scheduler transaction-failure test.
- Full regression with the isolated local PostgreSQL database enabled
  is recorded separately once the process has actually completed.

## Final validation (2026-12-13)

- Full Debian Python regression with the private, Unix-socket-only
  PostgreSQL 18.2 test cluster enabled: 286 passed, zero failures,
  zero skipped, one existing Starlette/httpx deprecation warning.
- JavaScript panel regression: one passed, zero failures.
- Dedicated PostgreSQL cluster stopped and verified inactive.
- Native code, shell, Git operations and real Chromium were not executed.
