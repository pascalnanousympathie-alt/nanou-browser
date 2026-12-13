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
free-eligible Llama 3.2 1B model. The workflow has two pure steps, no
provider invocations, sleeps, schedules, or external writes. No agent can
choose the model or execute a provider operation inside a workflow.
Do not increase quotas without capacity and billing review. Reservation
history is append-only in this candidate; production retention, global
rate limiting before DB access, provider timeouts and independent security
review are remaining gates.

## Deployment prerequisites

Use the dedicated Neon Free project/database nanou_browser_sandbox_cloud,
not owner preview data. Apply 001, then 002. For 002, execute the entire SQL
file in a transaction; do not split the PL/pgSQL function at semicolons.
Use a separate login named nanou_cloud_gateway. Grant only USAGE on
nanou_browser_sandbox and EXECUTE on reserve_cloud_attempt(TEXT,UUID,TEXT,UUID);
do not grant table reads/writes, schema CREATE, membership in admin roles
or the database owner password. The function uses SECURITY DEFINER with a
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
