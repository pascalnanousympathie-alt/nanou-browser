# Public sandbox encrypted profiles and manual-control boundary

This is an isolated development foundation, not an activated login service.
No live profile, real credentials, cookies from a real browser, merchant
operation or provider configuration has been accessed. The hosted owner
preview remains unchanged.

## Durable encrypted state

The internal SandboxProfileStore works with the existing dedicated
PostgreSQL sandbox ledger and its SQLite test backend. It uses a separate
sandbox_encrypted_profiles table, explicit verified tenant ownership,
AES-256-GCM and random nonces. Owner, profile identifier, exact HTTPS
origin, expiry and key identifier are authenticated as associated data.
A keyring is supplied by trusted host code; there is no default key,
automatic secret provisioning, or secret value in Git.

The same exact-origin and bounded state validation as LocalProfileVault
is reused. The initial contract rejects insecure or parent-domain cookies,
cross-origin state, unsupported IndexedDB/partitioned storage and oversized
values. Ten profiles per account and a maximum seven-day retention period
are enforced. Expired state is unavailable immediately; explicit internal
pruning removes expired rows. Reopening the database preserves encrypted
rows, not running Chromium processes. Approved access can lazily re-encrypt
a row with the active key without changing its expiry. Retiring an old key
before all of its rows have been migrated makes those rows unavailable.

## Consent and manual isolation

The internal ProfileConsentRegistry binds a one-use, 60-second permit to
the verified account, exact origin, purpose (save or restore), and exact
session/profile identifier. Permits are process-local and bounded. No
permit can be issued or consumed from the MCP principal context. A
separately authenticated human interface must supply independent evidence
of consent before issuing a permit. The registry is not itself proof that
a human approved anything. Raw storage state is internal only; it must
never be included in tool output, logs, URLs or public HTTP responses.

The existing public MCP runtime now supports an internal manual lease.
The lease acquisition and MCP execution use the same lock. A valid lease
blocks every model-facing session operation, including status, snapshot,
screenshots, navigation and closing; denied calls do not spend credits.
The lease is bound to the verified account, live session and lease ID.
A model request cannot acquire or release the human lease. On expiry or
human release the context is destroyed rather than returned to the agent.
Uncertain cleanup leaves the slot quarantined, not available for reuse.

The runtime still exposes only its previous eight MCP tools. There is no
new public endpoint for manual control, profile save/restore, login,
streaming video or input. The separate encrypted store is not yet wired
into live Playwright contexts or the hosted entrypoint. The new methods
are internal contracts for the next synthetic integration phase.

## Required before enabling a human login interface

- Separate, independently authenticated human channel with CSRF and
  origin protection, consent screen, short-lived scoped authorization,
  and clear audit and revocation semantics. Do not reuse the model's JWT
  as proof of human consent.
- Network-isolated, non-root Chromium worker and real browser tests. Test
  a synthetic site first; no existing owner profile or shared CDP.
- A manual input/display channel with no model-readable frames while
  private input is active. Capture and restore must be server-internal,
  bound to the active lease, approved origin and one-use consent.
- Validate profile restore in a fresh human-controlled context. Define
  how a human can explicitly authorize returning a sanitized context to
  the model. The present runtime intentionally closes it instead.
- Host-managed key rotation, durable database configuration, lifecycle
  cleanup, per-tenant abuse limits, privacy retention and independent
  security review. Revoking a persisted row is not revocation of an
  external identity-provider session.

No deployment, publication, billing activation or changes to the existing
Auth0 tenant are part of this delivery.

## Recorded validation (2026-12-12)

- Full Debian Python regression: 242 passed, 10 skipped, zero failures,
  one existing Starlette/httpx deprecation warning.
- All 10 dedicated PostgreSQL tests passed separately, including six new
  profile tests. The private local test cluster was stopped and verified.
- Three targeted manual-control MCP transport tests passed.
- JavaScript owner panel: one passed, zero failures.
- Syntax and staged diff checks passed. A targeted secret and unrelated
  project pattern scan found no match; this is not a full security audit.
- Only synthetic profile state and synthetic browser adapters were used.
  No real Chromium E2E, provider setup or deployment was performed.

## Synthetic human console integration

See HUMAN_CONSOLE.md. An explicitly composed, separate HTTPS-origin HTTP
console now links the internal lease, scoped consent, encrypted profile
store and opt-in single-origin Playwright demo adapter. It supports the
synthetic takeover/frame/input/save/close/restore/revoke workflow. No real
human provider, login, hosted route, live browser validation or default
entrypoint integration is enabled.
