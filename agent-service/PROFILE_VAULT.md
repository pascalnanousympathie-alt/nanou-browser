# Local encrypted profile vault — foundation only

This module is not registered as an MCP tool, not wired into Playwright, and
not copied into the hosted browser Docker image. No actual browser cookies,
credentials or existing user data are accessed by this change.

The owner-local SQLite vault stores browser state only as AES-256-GCM
ciphertext with a random nonce and authenticated metadata (owner, profile,
exact HTTPS origin, expiry and key ID). A private POSIX directory and
private regular database file are mandatory. Tests use random ephemeral
keys and synthetic state. It supports encrypted save, reopening the same
local store, metadata listing and revocation with owner isolation. The
initial policy rejects cross-origin state, parent-domain cookies, insecure
cookies, unsupported IndexedDB/partitioned storage, excessive state and
expired profiles. This intentionally excludes some complex SSO flows.

The module expects an independently verified owner approval before either
save_approved or load_approved is called. These internal Python functions
must never be exposed as MCP tools or return cookies to the model. Before
integration: implement a separate human-controlled login/consent interface,
one-time approval tied to session/profile/owner, restricted browser contexts
with exact origin and safe navigation, key rotation, audit/redaction,
encrypted durable cloud storage and tests against an isolated account.
Render Free's ephemeral filesystem cannot provide restart-safe cloud
storage; do not put real profiles in it. Keep keys in an owner-approved
secret manager, not SQLite, git, chat or logs. No key, database or live
profile has been provisioned.

## Dedicated PostgreSQL profile candidate
One encrypted, revision-guarded slot for a fixed owner and exact HTTPS origin, in separate database `nanou_browser_private_profiles` with runtime `nanou_profile_runtime`. Runtime has SELECT and UPDATE(sealed) only, verified TLS, independent AES-256 key. Explicit owner-key REST routes `/api/profile`, `/api/profile/save`, `/api/profile/restore`, `/api/profile/revoke`; the opaque MCP and OAuth tokens do not authorize them. State is captured in memory, validated by existing exact-origin policy and never returned by these routes. Restore refuses to replace an existing context and loads the origin root into a new context with routed cross-origin request rejection and WebSocket blocking. Browser interception is defense-in-depth, not a network sandbox; cross-origin redirect/subresource and egress-policy review remain rollout gates. Profile TTL maximum seven days; revocation removes the stored snapshot, not website sessions or already-open contexts. No arbitrary URL/tab restore, multi-origin SSO, auto-save/restore or live profile activation. Separate TLS/role/secret and explicit owner consent required; feature defaults OFF. Synthetic PostgreSQL and Chromium tests run in CI; no real cookies or existing workspace data touched.

## Candidate redirect defense in depth
Restored contexts now fetch each admitted request once with a bounded
timeout, no redirect following and no retry; abort all 3xx responses.
The exact HTTPS origin and public-host validation still run before the
fetch. This intentionally rejects even same-origin redirects and 304.
Network errors are not replayed, and response buffers are disposed.
A separate real Chromium regression uses only synthetic loopback HTTP
fixtures; it does not weaken production public-HTTPS checks. This is
not independent egress enforcement, DNS pinning or a response-size
guarantee. Some websites may not work with this conservative policy.
The feature remains disabled pending those gates, resource and website
compatibility tests, verified hosting and owner consent.

## Hosted staging evidence (2026-12-15)
The dedicated Neon Free development database and migration now exist, with the restricted runtime role deliberately NOLOGIN and a single empty snapshot. Existing workspace runtime cannot connect to the profile database or use the schema. External endpoint certificate and hostname validation negotiated TLS 1.3. The owner-only synthetic transaction verified backup copy/restore, length constraint rejection and rollback to the empty slot. This is not authenticated runtime verify-full, AES-GCM restore across restarts, or an owner-consent test. No real state or runtime key has been provisioned. Keep profiles OFF; see PR #15 comment 7738322581.
