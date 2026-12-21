# Nanou Browser · Pilot OAuth QA

The isolated pilot uses a fresh Neon Managed Better Auth project. It does not
share the owner issuer, login flow, client, storage, keys or browser. Never
replace an existing service with this image. The only browser destination is
https://example.org/ served by the local test fixture. No production browsing,
external data, payment, saved profile or account management is available.
Session and Free usage data are transient and cleared on restart. Durable
quota enforcement and the separate encrypted profile gates remain prerequisites
for any wider deployment.

## Setup

Use one free Render web service with agent-service/Dockerfile.neon-qa,
the repo root as build context, automatic deployments disabled, and /healthz.
Set NANOU_NEON_QA_ONLY=true and NANOU_QA_ISSUER to the dedicated branch's
Auth base URL. RENDER_EXTERNAL_URL provides the public origin. Keep the service locked by leaving NANOU_QA_ACCOUNTS unset for discovery tests.
After explicit approval, set NANOU_QA_ACCOUNTS privately to one or two comma-separated account IDs from
commercial_store.account_id using this issuer and individually approved
immutable Neon user IDs. Never authorize by email, login domain or a client
parameter. For pre-provisioned QA users, use the Neon email OTP screen. Enable the
email provider with OTP verification, require verified emails, disable new
sign-ups and keep localhost off. The page does not accept passwords. Codes go
directly to Neon using its SDK. Never log, share or store codes. A social
login may return account_not_linked for pre-created users. Do not bind a
Google profile by an email match or change the verification flag manually.

Configure the service's exact HTTPS origin as trusted in Neon. Use /auth/login,
 /auth/consent and /mcp on that origin. Enable CIMD, leave legacy dynamic
registration off, and require consent. NANOU_QA_CLIENT must match the exact
ChatGPT metadata URL shown for this connector. The default is the stable
client document. For a callback-specific client pin its actual document URL
before connecting. Do not enable wildcard redirects. Keep the OAuth queries
out of access logs. Use /auth/config only for public discovery parameters.

## Acceptance and rollback

Verify protected-resource discovery, S256, exact issuer and audience, user
consent and denial, then initialize and list eight tools. Create the fixture,
snapshot and close with each authorized account. Check cross-account denial
and status after expiry. Do not claim live refresh from signed test fixtures.
To disable the pilot suspend only its separate service and disable the QA
OAuth provider after accounting for unexpired grants. Owner service and
preproduction worker have independent releases.
