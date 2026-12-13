# Nanou Browser public edition - isolated development only

Product decision: Free 1,000 credits per month; Pro USD 5/month (no monthly
credit cap). Existing owner-only preview stays unchanged. Do not deploy this
branch to the existing service or publish it as a public app.

## Implemented, local sandbox only

- SQLite reference ledger, account key derived from authenticated issuer and
  subject, atomic monthly usage reservation, UTC calendar reset, paid-test
  expiry, idempotent sandbox checkout and settlement, concurrent cap tests.
- Papi signature verification over bounded raw bytes, five-minute timestamp
  window, strict JSON, a trusted read-back callback boundary, amount/currency/
  provider/reference/token/status verification. Test-mode entitlements never
  connect to production. No external checkout/network call or webhook route.
- Tenant policy classifies all 25 existing MCP tools, with ownership mapping
  for session/run/profile/workspace UUIDs. Reject unknown tools and cross-
  tenant IDs. Existing owner-wide saved credentials are not available to this
  prototype. Agent and multi-fetch are gated pending internal resource budgets.
- Read-only dashboard data contracts: account-scoped history and quota;
  aggregated sandbox admin view requiring separately verified admin role.

These modules are intentionally not imported by server.py or wired to the
MCP/REST transport. They do not change the current Auth0 resource server,
Docker/Render settings, existing credentials, or production.

## Payment architecture

Use a dedicated Papi Hosted Checkout integration, MGA amounts, MVOLA,
ORANGE_MONEY, AIRTEL_MONEY and BRED, authenticated provider read-back,
x-papi-signature HMAC-SHA256, duplicate detection and fail-closed sandbox-only
configuration. No other merchant's shop/application, secrets or users may
be reused. Validate the contract against current provider documentation and
a dedicated sandbox before deploying an integration.

Before provider E2E: confirm Nanou's dedicated approved sandbox shop, fixed
public callback origin, reference format and provider read-back contract;
configure credentials only in the dedicated secret manager. Papi's test
flag alone is not proof that a shop cannot move money. Reject live shop
responses; never expose a payment link before sandbox read-back. Do not
guess the MGA equivalent of USD 5; an approved server-side quote is needed.
The reference test amount is synthetic, not a commercial FX quote.

No automatic recurring charge capability has been established. Development
Pro expiry is 30 days per verified synthetic purchase; decide the actual
calendar/renewal/refund policy before launch. No recurring mandates, refund,
reversal, cancellation or real wallet/payment functionality is implemented.
Pending/failed events never unlock Pro. Production needs full reconciliation,
refund/reversal, entitlement revocation and customer notifications.

## Public launch gates (all remain mandatory)

1. Dedicated public OAuth issuer/resource/client, signed immutable subject,
   scope and audience validation. No public use of the static owner bearer or
   single-owner credential vault. Use independent verified admin RBAC.
2. Durable PostgreSQL migration and transaction isolation; authenticated
   identity ownership at every BrowserPool, RunRegistry, MCP dispatch,
   UI resource, REST endpoint, persistent profile and workspace operation.
   A pre-dispatch ownership table by itself is not sufficient: address
   concurrent close/expiry, stale mappings, background tasks and ID reuse.
3. Separate per-user browser/container quotas, concurrency, TTL, rate limits
   and network egress restrictions. Keep SSRF and high-impact action gates.
   No unrestricted shared filesystem, shared CDP, shell or credentials.
4. Persistent per-user encrypted profile storage with explicit owner consent,
   expiry/revocation, key management, auditing and synthetic E2E before any
   real account. Workspace stays owner-authorized and rooted separately.
5. Meter actual execution atomically before dispatch. Proposed initial policy:
   one credit per attempted browser action, status/UI/close/cancel free so
   exhausted users can clean up. Autonomous steps and batch fetch require
   their own bounded accounting to prevent quota bypass; retries need an
   explicit idempotency contract. Unlimited monthly credits does NOT imply
   unlimited concurrent sessions, compute, or provider quota.
6. Integrate web-hosted sandbox checkout with server-owned pricing,
   signature/read-back, payment idempotency, reconciliation, refund/reversal,
   expiry and dedicated credentials; no live payment without explicit go-live.
7. User and admin dashboard UI + authorization, audit, privacy deletion and
   usage/export controls. Reference data functions are not deployed UI.
8. Full Python and JS regressions on supported Debian, 25-tool real E2E,
   two-user adversarial isolation, concurrent metering and restart recovery,
   load/abuse tests and independent security review.
9. App submission checklist: public developer identity, support contact,
   HTTPS privacy and terms URLs, data-use disclosures, public test account,
   screenshots and review instructions. Verify current OpenAI listing and
   commerce requirements at submission; no public promotion before approval.
10. Confirm pricing, sustainability, infrastructure cost and privacy/terms
    with the owner before launch. Keep preview free and no production changes.

## Privacy / terms drafting notes (not a published legal policy)

Disclose browser URLs and content, account identity, usage and payment
metadata; distinguish third-party processors (identity, browser hosting,
model, Papi) and exact data flows. Do not store passwords, OTPs, cookies,
notification tokens or full web content by default; authenticated profile
storage requires a separate consent and retention policy. Document access,
export/deletion, revocation, retention, support and incident procedures.
State the exact free reset rule, Pro price and renewal period, cancellation,
refund conditions, taxes/currency, fair-use/concurrency rules, and prohibited
abusive uses. Do not invent a legal entity, support address, privacy URL or
legal jurisdiction; final approved values are still required.

## Validation on 2026-12-12

New targeted tests: 44 passed (commercial ledger, signed sandbox callback,
tenant policy, user/admin dashboard). Existing UI JavaScript: 1 passed.
Existing vault/workspace regression subset: 26 passed, 4 failed on Android
Termux; three require unavailable os.link, one requires missing MCP package.
The supported Debian PRoot invocation aborted with tracee/event.c assertion
IS_IN_SYSENTER before tests. Full supported-environment regression is still
required; no security gate was removed. The preview service stays on its
existing branch with autoDeploy disabled.

## Work-style capability expansion

See WORK_PARITY_ROADMAP.md for the 32-tool development inventory, remaining
60 proposed tools and release gates. The new PostgreSQL sandbox ledger is
an independently testable backend; it is not yet wired to hosted MCP,
public OAuth or real merchant payment operations. Owner preview remains
single-owner. Do not deploy this branch before the required isolation review.

## Separate multi-user MCP sandbox

See PUBLIC_RUNTIME.md for the opt-in, eight-tool stateless sandbox application
factory and its explicit OAuth, ownership and quota boundaries. This does not
publish a plugin, provision an OAuth provider, enable checkout or expose any
new hosted endpoint. No live customer credentials or data have been used.

## Public commerce boundary (2026-12-13)

The dedicated external Papi Sandbox checkout has been independently verified.
It is not the public MCP database or a live billing service. Current OpenAI
plugin guidelines allow existing paid accounts to sign in, but prohibit
selling digital subscriptions/credits or initiating upgrades through plugins.
Keep plugin account access separate from any independently operated website
billing. Do not put checkout links, prices or upsells in the plugin UI/tools.
See PRODUCTION_READINESS.md for recorded evidence, remaining release gates and
source links. No public launch or live charging is authorized by this note.
