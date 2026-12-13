# Papi Sandbox checkout candidate

A server-only checkout adapter now combines a local server-owned quote, a
durable one-shot POST claim and independent authenticated sandbox read-back.
The hosted payment URL must be HTTPS on Papi's payment form and match the
dedicated shop code and requested mobile provider. The link is returned only
after the sandbox flag, amount, currency, reference, status and notification
token have been checked. Creating a link does not activate Pro or move funds.

The POST endpoint has provider idempotency only while a link is live. Local
reservation deliberately prevents automatic second POST attempts even after
an ambiguous failure, expiry or settlement. Operators must reconcile using
authenticated GET before deciding whether a new order is appropriate.

No checkout routes are exposed, no real provider requests are made by tests,
and no live shop, API key or signing secret is included in this repository.
The operator must independently verify the dedicated sandbox shop and securely
provision its key before any external test. API key creation may require
Papi identity confirmation. Use only synthetic QA amounts and no real payer
phone/email. The final webhook deployment and commercial quote remain gates.

Provider contract:
https://docs.papi.mg/docs/api/payment-link/create-payment-link/
https://docs.papi.mg/docs/api/get-payment-link-status/
https://docs.papi.mg/docs/quickstart/


## Local recovery and webhook QA

The already-created test checkout can be recovered using an authenticated
GET after the provider reports PAID/SUCCESS, as documented by Papi. Recovery
requires the same owner, one-shot claim, bound notification token digest,
currency, exact amount, provider and provider payment reference. It is
operator-only, updates only the offline SQLite sandbox ledger and must never
be exposed as an unauthenticated endpoint or be treated as real Pro access.
Duplicate reconciliation and a later authentic callback share one atomic
settlement. No fee is inferred from the read-back response.

A separate, unmounted ASGI webhook factory verifies bounded raw bytes and
exactly one signature header before provider GET and ledger settlement.
Synthetic signed HTTP tests are not evidence of Papi webhook delivery.
An independently reviewed HTTPS callback receiver, a dedicated signing
secret and a new sandbox checkout with the callback URL remain required
for external webhook delivery validation. Existing links without a callback
URL are not silently recreated.

Reference: https://docs.papi.mg/docs/api/payment-link/get-payment-link-status/


## Dedicated callback checkout

The checkout candidate optionally accepts an operator-verified temporary
Cloudflare Quick Tunnel receiver, using only the exact HTTPS
`/sandbox/papi/notify` path. The URL is fixed at adapter construction,
not supplied by checkout users. The creation response must echo the same
notification URL before the hosted payment URL is exposed. A missing or
different echo stops the checkout and preserves the one-shot claim.

This is a deliberately limited QA configuration, not a general public
callback domain policy. The receiver must be a dedicated sandbox instance,
reachable over HTTPS, and have the dedicated signing secret securely
provisioned before creating a new test checkout. Do not attach this to
the existing noVNC tunnel. The existing paid order is not recreated.


## Stable receiver (dedicated Sandbox deployed)

The dedicated Render QA receiver uses a stable provider hostname,
not a changing Quick Tunnel. The checkout adapter requires an exact
operator-verified stable origin under the dedicated service-name pattern
and the existing callback echo check. Example names are not deployed URLs.
Render Free sleeps and loses local files; never store this ledger in its
ephemeral filesystem. Use a separately provisioned PostgreSQL database named
nanou_browser_sandbox_papi_webhook, TLS verify-full and a restricted runtime
role. Migration 007 adds the missing PostgreSQL one-shot claim and verified
callback evidence tables. The standalone papi_webhook_entrypoint:create_app
factory refuses root, unrelated databases, owner secrets and live mode.
Bootstrap 001, 006 and 007 separately; the runtime does not create schema.

Set the five dedicated Papi environment variables documented in the entrypoint
and NANOU_PAPI_WEBHOOK_DATABASE_URL via the provider's secure secret manager.
Run only this factory, with a non-root container, no browser or owner service,
no access logs, bounded concurrency, and a reviewed HTTPS ingress. Configure
a fixed 300 MGA synthetic quote. Keep the receiver warm only within the
approved QA window and Free quota; do not promise production uptime.

A signed-path marker and its settlement commit atomically and survive a
restart. Operator read-back alone does not create the marker. Synthetic
signature tests and ledger tests are NOT external Papi delivery evidence.
Papi automatically sends notifications once; on failure, use its official
dashboard resend and/or authenticated GET rather than creating another payment.
A real signed external receipt, secure credential provisioning and stable
service creation were validated on 2026-12-13; independent production
security review remains mandatory. See PRODUCTION_READINESS.md.

## Dedicated hosting image

Build `Dockerfile.papi-webhook` only; the image excludes Chromium and the
owner app. The non-root host factory requires an explicit mode:
`NANOU_PAPI_WEBHOOK_HOST_MODE=disabled` for initial provisioning (all
non-health HTTP routes return 503, no provider or database access), or
`active` after the dedicated credentials and database are securely
configured. An active startup with invalid config fails closed.
`GET /healthz` distinguishes the two modes without returning secrets.
Use a separate Free service for bounded QA, auto-deploy off, no keepalive
scheduler or paid fallback. The hosted image and synthetic tests do not
prove an external callback. Do not activate or create another checkout
until the actual service configuration and signed-path gates pass.

## Bounded missing-callback recovery

The operator-only `papi_sandbox_recovery.reconcile_known_orders` helper
accepts at most 20 distinct known Sandbox references. It skips unclaimed,
unbound and settled orders before any provider access, obtains authenticated
GET read-back outside the database transaction, and uses the existing atomic
settlement. It stops the batch on transient provider failure. Its results
contain only counts and never manufacture a signed callback receipt. It is
not mounted on any HTTP/MCP surface and is not an enabled scheduled job.
