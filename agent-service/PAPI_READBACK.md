# Dedicated Papi read-back adapter (sandbox candidate)

The Papi Hosted Checkout read-back response is a JSON envelope with data.
Whole MGA amounts may be represented as JSON decimals, including 25000.0.
The callback boundary and the GET adapter parse numbers exactly and accept
only integral bounded MGA values, preserving the strict integer ledger.
The signature verifier accepts at most two v1 values for documented key
rotation. All existing test-mode, tenant, token, amount and idempotency
gates remain.

PapiSandboxReadback is server-only and opt-in: the operator must verify the
dedicated shop is Sandbox before constructing it with its own API key.
It performs a bounded GET to the fixed official endpoint, refuses redirects,
rejects live read-back, and does not create checkout links or expose a route.
Provider personal details and payment links are excluded from returned data.
The key must be provisioned in a trusted secret manager, never copied from
another project's shop or entered in chat.

Official contract:
https://docs.papi.mg/docs/api/get-payment-link-status/
https://docs.papi.mg/docs/developper-guide/securing-notifications/

Regression uses fake HTTP responses and synthetic credentials only.
The actual dedicated merchant, provider E2E, checkout creation and webhook
deployment remain release gates. No live money or public entitlement.
