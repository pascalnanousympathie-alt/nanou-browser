# Public sandbox runtime - development only

The existing hosted owner preview remains unchanged. This branch adds a
separate application factory, not an enabled public service, and does not
modify the Auth0 tenant, merchant, plugin visibility, deployment or credentials.

## Authentication boundary

- Dedicated, explicitly configured OAuth issuer, JWKS, resource, client and scope.
- The same fixed-algorithm JWT signature, expiration, audience, client and scope
  validation as the owner verifier, without accepting the owner subject as
  a universal authorization bypass.
- A dedicated namespaced signed boolean user-access claim is required. The
  authorization server must issue it only for interactive user grants, never
  client credentials. Machine identities are rejected. The actual provider
  policy and separate client/resource/issuer have not been provisioned.
- Account ID is derived from the verified issuer and immutable subject, never
  from an email address, tool argument, or header supplied as identity.
- Stateless MCP transport reauthenticates each POST; no stateful MCP session
  identifiers are accepted. Request principal is scoped to the request and
  cleared afterwards. Host/origin validation remains enabled. No owner
  REST endpoints or static bearer fallback are mounted.

### Renewal and recovery

Renewal is off by default. To test it, set
`NANOU_PUBLIC_OAUTH_REQUEST_OFFLINE_ACCESS=true` on both the dedicated public
worker and its separate Auth0 post-login Action. The issuer must support grant
metadata, rotating refresh tokens and offline access for this client and API.
Use the dedicated sandbox issuer, never the owner Preview settings. Confirm
consent and test a refresh after expiry before treating it as available.

Discovery and the authorization challenge then request `offline_access`
alongside the required API scope. The Action marks the interactive code grant
with the intended resource and checks the marker, tenant, client, resource
and user on refresh. Missing markers fail closed. Older unmarked grants need
a new interactive authorization. The MCP worker only verifies access tokens.

After a transport reconnect, call `browser_session_status` without an ID.
It returns only the caller's validated live handle and `connected`, or
`no_active_session` if there is no live slot. A manual lease, quarantine
or missing ownership binding prevents recovery. A worker restart still ends
the live browser. Recovery never imports cookies or opens a billable session.
The unauthenticated GET or HEAD `/healthz` checks process liveness only.

If Chromium exits, its page closes or its renderer crashes, the next owner
turn or maintenance pass cleans up that slot. A successful cleanup makes
`browser_session_status` return `no_active_session`. Opening a replacement
requires a new explicit request. A transport timeout alone does not close a
page. Manual control retains its lease and an uncertain teardown keeps its
slot quarantined. No page action is automatically replayed.

### Staying connected during manual control

The optional local browser connector also accepts an empty argument object
for `browser_session_status`. Manual control remains separate from MCP.
In the synthetic human console, a successful click, keystroke, text entry
or **Continue manual control** renews the current three-minute idle window.
The console displays the control deadline and the latest time for another
independent login. Loading a page, fetching a frame and calling MCP never
renew human control. Expiry closes the browser without releasing it to AI.

The default console login expires after ten minutes of inactivity or one
hour total, whichever comes first. Starting, restoring or continuing manual
control counts as activity. The trusted callback can still request a fixed
shorter lifetime. A renewal cannot exceed that lifetime or revive a revoked
or expired login. These timers do not change Auth0 or third-party logins.

## Browser dispatch and quota

The new sandbox registers exactly eight existing browser tools: session create,
status, navigate, snapshot, form controls, scroll, screenshot and session close.
The existing owner source inventory remains 32, and the installed preview is
unchanged. These are not eight additional product tools.

Each verified account has its own BrowserPool and at most one browser session.
Independent accounts run concurrently. Up to eight pending operations for
the same account wait in order for up to 15 seconds each. Human and model
calls use the same account lock. A blocked call never holds another
account's lock. Opening a browser reserves capacity before authorization.
Idle cleanup skips running calls and quarantines uncertain cleanup.
Every normal session operation requires both
the live owner mapping and the durable ownership gate. The account is chosen
from the verified request principal, not the requested session ID.

The sandbox ledger reserves one credit before attempted billable execution.
Status and close are free; the owner can retry close even if the ledger is
unavailable. Quota exhaustion and failed storage do not fall back to unmetered
execution. If browser cleanup fails, the slot remains quarantined rather than
being reallocated. Expiry is checked on requests and by a maintenance task at
the ASGI application lifetime (not per stateless MCP request).

The concrete browser adapter requires a non-root worker and sandbox-enabled
Chromium, refuses shared CDP, disables downloads, service workers and
WebSockets, restricts HTTP navigation and requests to a small explicit HTTPS
test-origin allowlist, and closes extra popup pages. Browser-layer request
checks alone do not provide a complete network isolation guarantee. A real
isolated worker with enforced DNS/network egress policy, process limits and
Chromium E2E is mandatory before any wider exposure. Do not use real accounts
or credentials with this sandbox.

## Configuration and execution boundary

There is no automatically enabled public app. The public_entrypoint:create_app
factory is explicit and intended for a separate local development worker.
It fails closed unless NANOU_PUBLIC_SANDBOX_ONLY is exactly true, the process
is non-root and owner preview configuration is absent. The following
variables are distinct from the owner preview configuration; do not put
values in Git or chat:

- NANOU_PUBLIC_OAUTH_ISSUER, NANOU_PUBLIC_OAUTH_JWKS_URL,
  NANOU_PUBLIC_OAUTH_RESOURCE, NANOU_PUBLIC_OAUTH_CLIENT_ID,
  NANOU_PUBLIC_OAUTH_SCOPE, NANOU_PUBLIC_OAUTH_USER_ACCESS_CLAIM
- NANOU_PUBLIC_DATABASE_URL: dedicated sandbox database (not owner/merchant DB)
- NANOU_PUBLIC_TEST_ORIGINS: comma-separated canonical HTTPS test origins
- NANOU_PUBLIC_TEST_PRICE_MGA: synthetic quote only, not the approved Pro price
- `NANOU_PUBLIC_MAX_ACCOUNTS` sets the concurrent browser budget per worker
  (default 2, positive integer). Size it for the worker's measured CPU and
  memory. The prior four-pool ceiling no longer applies.
- `NANOU_PUBLIC_IDLE_SECONDS` sets idle expiry (default 1800, minimum 60).
  Human control retains its independent lease expiry. Hosting sleep, shutdown
  and resource limits can end a session sooner. Use one worker until shared
  session routing is available.

Only after the isolated worker and provider policy have been reviewed should
the local factory be launched (uvicorn public_entrypoint:create_app
--factory --host 127.0.0.1 from agent-service with required dependencies).
Do not expose its port or attach this factory to the existing Render service.
No cloud deployment, actual OAuth provider configuration or real checkout is
part of this change. A production implementation also needs bounded database
pooling, per-tenant rate limits, resource budgets and independent review.

## Free QA gate

Run `python agent-service/ci/preview_gate.py` for one bounded read of the QA
health endpoint. The default path never contacts a payment service or imports
the merchant client. The startup probe uses two independent Free identities
with no paid grants, and checks exactly one opening and one snapshot per user.
A dropped reply, recovery, status calls and denied cross-account access must
not add usage. Loss of the third test page must release its slot while the
other user's browser stays available. The test continues to require a verified
TLS database, encrypted profiles and a completed restore and revocation.
A saved checkpoint alone is incomplete. The separate commercial fixtures
remain opt-in for local tests. A passing QA probe does not validate real
external OAuth identities or publication.

## Verification scope

Tests use synthetic signed JWTs, actual FastMCP/ASGI tools/list and tools/call
transport, synthetic browser page adapters, SQLite and a separately initialized
PostgreSQL sandbox when explicitly selected. They verify request identity,
wrong-token rejection, exact tool inventory, cross-account denial, charging
before dispatch, cleanup, quota exhaustion and restart-safe usage. A separate
Chromium suite exercises session recovery with a renewed synthetic identity,
manual takeover and isolation. It does not test live provider login. Browser
sessions remain ephemeral; durable ownership and usage do not restore cookies.

Hosted Chromium CI also saves an explicitly approved synthetic preference in
a disposable PostgreSQL cluster, exits the ASGI process, restarts PostgreSQL,
and creates a fresh application and browser. The test checks that only the
original account can restore the preference with fresh confirmation, that
model access is blocked during manual control and that revocation prevents
further restores. The fixture uses an ephemeral test key and local sockets.
It does not connect to a hosted customer database or enable profile storage
in the public entrypoint.

Next P0 gates: actual dedicated OAuth consent/provider configuration; approved
network-isolated Chromium worker and real browser tests; encrypted per-user
profiles with explicit human approval, revocation and key management; manual
takeover exclusion before login or any tool that writes to a page. Agent
execution, uploads/downloads, terminal, filesystem and payments are still
disabled in this public runtime.

## Recorded test evidence (2026-12-12)

- Debian Python 3.13.5: full regression 233 passed, 4 skipped, zero failures;
  one existing Starlette/httpx deprecation warning.
- Separate PostgreSQL 18.2 Unix-socket-only cluster: all 4 dedicated database
  tests passed, including authenticated MCP usage across application reopen.
  The test cluster was stopped and verified inactive.
- JavaScript owner panel: 1 passed, zero failures.
- Actual MCP transport tests used synthetic signed tokens and fake browser
  adapters. Source inventory: 32 owner tools and 8 restricted sandbox tools.
- Source syntax and staged diff checks passed; targeted secret/unrelated
  project pattern scan found no match. This is not a full security audit.
- No live provider setup, real Chromium E2E, Docker build, public deployment,
  payment, or production change was performed.

## Encrypted profiles and manual lease follow-up

See PUBLIC_PROFILES.md. The sandbox now includes a separate internal
encrypted profile store, scoped one-use consent permits, and a runtime
manual-control exclusion gate. The public MCP tool inventory remains
eight. No actual browser state capture/restore, manual input/display
channel, or human login endpoint is enabled.

## Isolated hosted preproduction check

The separate test web service uses Dockerfile.public-sandbox with the command
`uvicorn preprod_probe:app --host 0.0.0.0 --port 8080 --no-access-log`.
Only GET and HEAD on /healthz are available. No exposed MCP route, account,
browser commands, callbacks or remote triggers. The fixed probe runs once at
startup as a non-root user. It launches two sandboxed browsers with an
intercepted synthetic page, checks cross-account exclusion and tests profile
recovery. The request handler returns only liveness and fixed outcome fields.
HTTP 200 alone never proves the checks passed.

Set NANOU_QA_PROBE_ONLY=true and NANOU_QA_DB_HOST to the direct Neon host.
Use a separate empty nanou_browser_sandbox_preprod database. Bootstrap the
preprod/01_fixture_store.sql migration once as the database administrator.
Provision the nanou_preprod_profiles credential separately in the platform's
secure dashboard. Do not reuse a private profile role or grant membership in
other roles. Use only the dedicated direct connection URI in the protected
NANOU_QA_DATABASE_URL variable and a separate high-entropy random
NANOU_QA_PROFILE_KEY of at least 32 characters generated by the secret manager.
Do not place credential values in code, test reports or commands.

The backend enforces verified hostname and certificate checks, channel binding,
an exact role and database and forced row policies. Trusted server code sets
scope inside every transaction. Row policies help contain missing tenant filters.
They do not protect against an attacker controlling the trusted server.
Only synthetic data is permitted. A separate review and authenticated user
consent are required before adapting the storage layer for real users.

With the database and key configured, check for checkpoint_saved, restart the
same isolated worker within 24 hours and verify restored_and_revoked. If any
prerequisite fails, keep the user-facing service disabled. Never turn off the
browser sandbox to make a test pass. Before retiring the fixture, invalidate
its dedicated credential and remove the fixture settings.
