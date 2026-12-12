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

## Browser dispatch and quota

The new sandbox registers exactly eight existing browser tools: session create,
status, navigate, snapshot, form controls, scroll, screenshot and session close.
The existing owner source inventory remains 32, and the installed preview is
unchanged. These are not eight additional product tools.

Each verified account has its own BrowserPool and at most one browser session.
The local sandbox allows two active account pools by default (hard maximum
four), with globally serialized operations, bounded call time, idle expiry and
quarantine for uncertain cleanup. Every normal session operation requires both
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

Only after the isolated worker and provider policy have been reviewed should
the local factory be launched (uvicorn public_entrypoint:create_app
--factory --host 127.0.0.1 from agent-service with required dependencies).
Do not expose its port or attach this factory to the existing Render service.
No cloud deployment, actual OAuth provider configuration or real checkout is
part of this change. A production implementation also needs bounded database
pooling, per-tenant rate limits, resource budgets and independent review.

## Verification scope

Tests use synthetic signed JWTs, actual FastMCP/ASGI tools/list and tools/call
transport, synthetic browser page adapters, SQLite and a separately initialized
PostgreSQL sandbox when explicitly selected. They verify request identity,
wrong-token rejection, exact tool inventory, cross-account denial, charging
before dispatch, cleanup, quota exhaustion and restart-safe usage. They do not
exercise a real identity-provider login or real Chromium instance. Browser
sessions remain ephemeral; durable ownership and usage do not restore cookies.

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
