# Zero-budget cloud sandbox candidate

This is a separate, explicitly opt-in candidate. It is not the installed
owner plugin, a public login, a commercial agent, or an arbitrary cloud
terminal. No merchant data, account-wide API token or paid fallback.

## Flow

Verified public MCP OAuth -> CloudSandboxClient -> HTTPS HMAC-signed
fixed request -> Cloudflare Worker -> Neon SQL atomic reservation ->
one native binding call. The only four additional MCP operations are
cloud_ai_probe, cloud_browser_probe, cloud_workflow_start and
cloud_workflow_status. No arbitrary prompts, HTML, URL, credentials,
code, external connector, or account identity can be supplied by callers.

The worker is disabled by default: the committed configuration sets
NANOU_FREE_PLAN_VERIFIED=false, workersDev=false, previewUrls=false.
Only the dedicated synthetic gateway may be enabled after verifying the
actual Cloudflare account's Free plan and remaining shared-account quota.
The gate is an operator assertion, not a provider billing check.

## Metering

Migration 002_cloud_budget.sql adds two tables and an atomic reservation
function. It uses the same transaction advisory lock as the existing
monthly-credit ledger and the database UTC clock. Every provider attempt,
including workflow status, consumes one monthly credit. Free accounts are
capped at 1000; synthetic Pro accounts remain subject to daily caps.
Daily per-account/global caps are AI 3/20, browser 1/2, workflow 2/10,
workflow status 10/50. Concurrent calls and duplicate request IDs fail
closed. Only the owner of a previously reserved workflow may poll it.
A reservation commits before dispatch. No retry or refund follows an
ambiguous failure. The provider IDs combine the authenticated account
hash and UUID. The 3-day status window corresponds to Free retention.

These are attempt caps, not a provider-side hard monetary cap or a guarantee
about other services sharing the Cloudflare account. Browser usage is a
one-shot fixed synthetic HTML screenshot with JavaScript and outbound
requests disabled and short timeouts. It returns PNG length/fixture only;
the AI probe is one fixed eight-output-token instruction using the
Llama 3.1 8B fast model. The workflow has two pure steps, no
provider invocations, sleeps, schedules, or external writes. No agent can
choose the model or execute a provider operation inside a workflow.
Do not increase quotas without capacity and billing review. Reservation
history is append-only in this candidate; production retention, global
rate limiting before DB access, provider timeouts and independent security
review are remaining gates.

## Deployment prerequisites

Use the dedicated Neon Free project/database nanou_browser_sandbox_cloud,
not owner preview data. Apply migrations 001 through 005 in order. For function migrations, execute the entire SQL
file in a transaction; do not split the PL/pgSQL function at semicolons.
Use the API-managed login nanou_cloud_gateway_runtime described below. Grant only USAGE on
nanou_browser_sandbox and EXECUTE on reserve_cloud_budgeted_attempt(TEXT,TEXT,UUID,TEXT,UUID);
do not grant table reads/writes, schema CREATE, membership in admin roles
or the database owner password. The reservation wrapper uses SECURITY DEFINER with a
fixed trusted search_path and is explicitly revoked from PUBLIC.
Review the dedicated role's effective privileges before binding its TLS
connection string to the Worker. Never commit DSNs or signing keys.

The separate Worker needs a server-generated 32-byte random HMAC key as
NANOU_GATEWAY_SECRET and a dedicated role DSN as NANOU_PUBLIC_DATABASE_URL.
The Python public sandbox must use the same database for its own ledger,
explicitly set NANOU_PUBLIC_CLOUD_ENABLED=true and set
NANOU_PUBLIC_CLOUD_GATEWAY_ORIGIN plus NANOU_PUBLIC_CLOUD_GATEWAY_SECRET
using its trusted secret storage. Do not expose the signing key or use
the existing owner OAuth/credentials. No automatic public route or
production deployment is configured.

Build with the pinned cf toolchain on standard public GitHub Linux,
without provider credentials. Node tests use fake native bindings;
Python tests exercise real MCP transport with signed test OAuth and mock
HTTP; the database gate uses a real disposable PostgreSQL cluster.
Actual deployed Worker + real bindings + dedicated Neon connection,
separate public OAuth login and live plugin validation are separate
release gates. Do not claim they passed based on synthetic tests.

References:
- https://developers.cloudflare.com/workers/platform/pricing/
- https://developers.cloudflare.com/workers-ai/platform/pricing/
- https://developers.cloudflare.com/browser-run/quick-actions/
- https://developers.cloudflare.com/workflows/reference/pricing/
- https://developers.cloudflare.com/cf/projects/

## Account-wide budget guard (migration 003)

The public Account Entitlements endpoint is an Account Read API. A successful
empty result is NOT proof of Workers Free; a standard account type is not a
plan either. A dashboard/entitlement report from a separate authorized
session can supply manual evidence, but record the exact account, timestamp,
source and explicit resolved Free tier. Do not invent or use an undocumented
dashboard endpoint. Billing Read is not needed if a supported plan proof is
available by another authorized route.

Cloudflare GraphQL Analytics can read the daily account totals using the fixed
query in cloud_gateway/budget_preflight.mjs with Analytics Read. Use the
existing trusted control-plane connector, not a Cloudflare account token
in the Worker. Empty successful aggregates mean zero observed samples,
not guaranteed zero usage. Reject partial/missing/failed responses.
A trusted control-plane writer validates the exact account and UTC day using
createSnapshot, then inserts or updates the singleton cloud_budget_snapshot
record under the common ledger advisory lock. The gateway cannot read or
write this table directly. The privileged writer must not renew stale or
unverified plan evidence. No record is created by migration.

The runtime uses only reserve_cloud_budgeted_attempt. Migration 003 revokes
the old function grant from the dedicated gateway role, if present, and
grants the new wrapper. It fails closed if plan evidence exceeds 24h or
analytics exceeds 15 minutes, the UTC day changes, or account IDs differ.
Worker request threshold 80,000/day, AI threshold 8,000 observed neurons/day,
and browser threshold 480,000 observed ms/day leave headroom in the shared
account; these are conservative application thresholds, not billing
guarantees. The local atomic daily and monthly caps still apply. Browser
probes are independently disabled by default. No paid fallback. Configure
the exact account tag in NANOU_CF_ACCOUNT_TAG only in the dedicated Worker.
Keep NANOU_FREE_PLAN_VERIFIED=false until a valid isolated smoke release.

Remaining deployment gates: a verified plan evidence source with automatic
refresh via an authorized control plane (or a time-limited manual smoke
lease); secure credential provisioning for the NOLOGIN Neon gateway role;
real native binding smoke; live public OAuth/MCP. Analytics may lag; the
platform's actual Free entitlement is the primary cost protection.

## Agent Lee handoff and trusted refresh (migration 004)

Agent Lee reported a resolved Free tier from its internal getAccountEntitlements
tool; this is not a documented REST plan endpoint. A report provided by the
authorized operator is recorded as agent_lee_attested, with the original
UTC observation timestamp, not verified_entitlement. The source expires
under the existing 24-hour plan lease. Never renew its timestamp by merely
refreshing usage. No production cost guarantee follows from a report or
GraphQL telemetry alone. Do not intentionally exhaust quota as a test.

Migration 004 adds publish_cloud_budget_snapshot, available to the schema
owner (or an explicitly approved dedicated control-plane role) only.
Call it from the trusted control plane with the original plan source/time,
exact account, fresh same-day Analytics observation and validated totals.
It rejects stale, future, cross-account or reordered observations and keeps
same-day counters nondecreasing. The gateway cannot publish evidence.
Only a real current plan source and a separately authorized recurring
Analytics reader can keep the lease fresh automatically. The current MCP
session can refresh on demand; it is not a continuously running service.

The public Linux cloud-build job exports at most 1 MiB of public-source
compiled JS modules and a commit/hash manifest as a one-day CI artifact.
No credentials, source maps, generated provider configuration, deployment
or production promotion is included. Use exact artifact identity and verify
all module digests before preparing a separate, closed sandbox upload.

## API-managed role fix and runtime smoke (migration 005)

A PostgreSQL-created NOLOGIN role is not a suitable password-provisioning
target for the Neon API. Leave nanou_cloud_gateway NOLOGIN. Create
nanou_gateway_login_scope as an empty schema; the two new API-managed
roles must use access=read_only, schemas=[nanou_gateway_login_scope],
and the exact dedicated database. Never put data or other objects in
that schema. Use migration 005 to grant the runtime only EXECUTE on
reserve_cloud_budgeted_attempt and the separate publisher only EXECUTE
on publish_cloud_budget_snapshot. Verify no neon_superuser membership,
no application table privileges, no schema/database CREATE and no
cross-role function privileges before delivering credentials. The
Worker validates the new exact TLS DSN role nanou_cloud_gateway_runtime.
The old role stays disabled and is not a fallback.

The optional operator command npm run refresh-budget runs once, not a
continuous poller. Inject NANOU_CF_ACCOUNT_TAG, NANOU_PLAN_ATTESTATION
(the original account-bound JSON attestation), NANOU_BUDGET_PUBLISHER_DSN,
and an officially authorized Account Analytics Read-only token
NANOU_BUDGET_ANALYTICS_TOKEN through a host secret store. With the existing
MCP, read GraphQL and publish as the dedicated publisher without creating
a new token. A standalone command still needs its own authorized Analytics
credential; no access to the internal Agent Lee tool is assumed. A fully
automatic plan proof needs an independent supported plan source.
Do not renew a Lee timestamp by reading Analytics. Polling Neon on a
15-minute lease can consume Free compute while idle, so prefer on-demand
refresh and let leases expire when unused.

The separate operator-triggered NanouRuntimeSmokeWorkflow is disabled by
default and has no schedule or public endpoint. It performs only fixed
synthetic HMAC authentication, one metered AI call, replay rejection,
and one pure child workflow through the real gateway handler. The
instance ID deterministically determines reservation IDs, so a replay
cannot spend the same reservation twice. Enable it only for a verified
isolated smoke, then close its flags again. No user credentials, URLs
or user data are accepted. A successful internal smoke is not a public
MCP OAuth end-to-end test.

Runtime smoke observation: the Cloudflare REST instance API stores
params as a JSON string. The private smoke now accepts only the exact
string {"version":1} or the equivalent one-field object; it rejects
all other inputs. The smoke flag check and payload check report distinct,
sanitized errors. A failed smoke must restore the closed version and
must never be retried without checking actual provider/ledger evidence.

Model lifecycle correction (2026-12-13): the private smoke reached the
real Neon reservation and returned a provider 502. Cloudflare's Nov 5
2026 changelog confirms Llama 3.2 1B stopped returning responses on
Nov 20 2026. The fixed diagnostic now uses the documented active
@cf/meta/llama-3.1-8b-instruct-fast model, with the same 8-output-token
bound and no fallback. A provider failure remains a consumed attempt;
never refund or replay it automatically. The closed deployment remains
the default.
https://developers.cloudflare.com/changelog/post/2026-11-05-planned-model-deprecations/


## Private quota administrators (migrations 006 and 007)

The operator may seed exact email addresses into quota_admins in the private
dedicated database; never commit actual addresses to the public repository.
Rows begin unbound, with valid_until=0. No quota exemption is active until a
verified Google identity authenticates through the separate public OAuth
resource. Configure NANOU_PUBLIC_OAUTH_ADMIN_EMAIL_CLAIM as a distinct
resource-origin /claims/verified_google_email URL. The trusted IdP action
must emit only the following object, derived from the authenticated Google
connection and provider-controlled verified email (never user_metadata,
request attributes, or client claims): {"email":"<verified identity>",
"email_verified":true,"connection":"google-oauth2"}. The access token must
also pass the existing issuer, audience, client, scope, expiry, and signed
interactive-user checks. Only google-oauth2| subjects qualify.

The first matching verified identity permanently binds its issuer/subject
hash to the allowlist row. A different subject cannot claim it. Each
authorized request refreshes a lease for at most 15 minutes, never beyond
token expiry. Missing or invalid verified identity removes the lease;
removing the allowlist row revokes the exemption. Rebinding a subject is
an explicit operator action, not an app tool. No privileges are granted
to billing, credentials, other users' sessions/files, the platform account,
or production. The quota admin plan is not paid Pro.

Admin attempts are still recorded. They bypass the 1000 monthly credits
and the cloud per-account daily attempt cap; the global daily operation caps,
Free evidence freshness, telemetry thresholds, replay protections, ownership,
concurrency and provider hard limits are unchanged. Migration 007 replaces
the existing private reservation function; do not grant it directly to
the gateway. No runtime role may edit the private allowlist. Public OAuth
and the signed email claim must be configured and verified before any
real administrator can acquire a lease.

## Isolated identity-provider and image release candidate

The versioned Auth0 Post Login Action is `auth0/public_post_login.cjs`.
Configure its four exact values in the dedicated sandbox tenant:
NANOU_PUBLIC_TENANT_ID, NANOU_PUBLIC_CLIENT_ID, NANOU_PUBLIC_RESOURCE
and NANOU_PUBLIC_GOOGLE_CONNECTION_ID. The resource is the exact HTTPS
/mcp audience. Do not install this action into the existing owner tenant.
It emits user_access only for the isolated tenant/client/resource and OIDC
authorization-code transaction. It emits verified_google_email only for a
single verified Google primary identity and the selected connection.
Neither linked identities nor metadata can grant quota exemption. The
initial release requires a new authorization-code login when its short
access token expires; refresh-token and other grant types are deliberately
not enabled until separately validated. No real emails or OAuth credentials
are in source. Deploy and attach the Action only after the isolated
tenant/client/API and Google connection have been independently verified.
The operator must complete real user login/consent; never simulate it.

Dockerfile.public-sandbox packages the separate public entrypoint as non-root;
CI checks import and closed startup without network or credentials. It is a
build candidate, not proof that a hosting provider permits Chromium's sandbox
or that real OAuth and provider traffic work. Do not replace the owner image.
The minimal entrypoint currently registers eight browser tools and, when
explicitly configured, four cloud probe tools; the other composed development
tools are not automatically deployed. Host-level network isolation, a dedicated
least-privilege application database identity, an actual isolated OAuth
configuration, and authenticated MCP E2E are still release gates.

For Browser Run, the existing private runtime smoke Workflow accepts only the
additional fixed fixture {"version":1,"operation":"browser"}. It calls the same
HMAC gateway with one deterministic browser reservation and never invokes AI or
creates a child workflow. Enable only on the closed, exact CI candidate after
refreshing budget evidence and confirming browser headroom; restore all flags
after terminal status. This tests a synthetic screenshot, not a public browser
session or arbitrary website. No retries or paid fallback.
