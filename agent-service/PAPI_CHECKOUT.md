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
