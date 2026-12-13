# Nanou Browser production readiness — 2026-12-13

## Verified QA milestone

- Stable dedicated Render Free receiver; auto-deploy disabled; approved branch
  feat/public-edition-sandbox; deployed revision
  9cc1447a6c865f80d68cf42c1b5910c7623025df.
- Public HTTPS health reported active Sandbox, malformed signature returned
  HTTP 400 and unrelated MCP route returned HTTP 404.
- Dedicated PostgreSQL 16 Sandbox database, six required tables, separate
  non-superuser runtime role, no schema CREATE, verified TLS at the client.
- Actual Papi-hosted MVola simulated payment (300 MGA) on 2026-12-13 at
  20:18:38 Madagascar time. Provider-authenticated GET confirmed
  isTestMode=true, PAID/SUCCESS, exact provider reference and amount. Merchant
  notification independently found in Gmail. No real funds moved.
- Genuine callback receipt persisted at 17:18:56 UTC / 20:18:56 Madagascar.
  Database confirmed one signed receipt, one settled order, active Sandbox
  Pro, expiration 2027-01-12 17:18:56 UTC. These counts do not themselves
  prove an actual duplicate replay or a second-account attack.
- Linux CI 418 regression tests, 0 failures/errors/skips; all four jobs passed:
  https://github.com/pascalnanousympathie-alt/nanou-browser/actions/runs/49131603756
- Synthetic duplicate-settlement and wrong-owner regression tests passed.
  The separate hosted ledger replay/isolation test is recorded only when
  its actual output is available.

No customer identifiers, API tokens, signing secrets, database credentials,
checkout URLs or raw webhook bodies belong in this public-source record.

## Launch lanes

### Public ChatGPT plugin

As of 2026-12-13 the official plugin guidelines restrict commerce to eligible
physical goods. Digital subscriptions, credits and upgrades may not be sold
directly or indirectly through the plugin. Existing paid account sign-in and
access to already-included features are permitted. An informational plan page
may explain entitlements, but must not lead into an upgrade/checkout action
from the plugin. Treat independent website billing as a separate product
surface, not a route around plugin review. Confirm the current guidelines
and obtain any necessary platform approval before publication.

No public MCP checkout tools, merchant keys, shared QA billing database,
direct checkout links or upsell UI. Require verified interactive OAuth,
tenant-bound entitlement reads, bounded execution, security review and the
publication evidence in PUBLIC_EDITION.md. The current Sandbox is not the
approved public product. No production publish or plugin visibility change.

### Independent website billing

Papi requires successful, failed and timeout scenario testing, integration
review, correctly configured result URLs and a production-mode merchant
application. The existing dedicated Sandbox shop must stay Sandbox; create a
separate, explicitly approved production shop only after release readiness.
Production mode creates actual debits, so never reuse the existing test
credentials, test quote, database, callback receiver or deployment.

The current synthetic 300 MGA quote is NOT the USD 5 commercial price.
Before live collection: approve exact server-side MGA pricing, manual
renewal and expiry, refunds/reversals and entitlement revocation, customer
notifications, applicable terms/privacy, production merchant verification,
and a separate secure secret provisioning process. Do not advertise
recurring automatic charging without a documented supported contract.

### Availability and recovery

Papi sends its automatic notification once; a failed delivery can be
recovered by a dashboard resend or authenticated status GET. Render Free
sleeps after idle traffic and is documented as unsuitable for production.
The Free receiver is a QA system, not a production payment SLA. A separate
reliable ingress, persistent ledger, bounded reconciliation, monitoring,
backup/restore and operator recovery must pass before live charging. The
bounded Sandbox recovery helper is an isolated code candidate, not a
production scheduler or guarantee of delivery.

## Decision

GO for the verified Sandbox milestone only. NO GO for production
collection and public distribution until all applicable gates are evidenced.
Do not incur paid hosting or change production configuration without
explicit approval. A passing test suite is not a substitute for actual
production architecture or independent review.

Official references checked 2026-12-13:
- https://docs.papi.mg/docs/developper-guide/preparing-for-production/
- https://docs.papi.mg/docs/developper-guide/application-management/
- https://docs.papi.mg/docs/developper-guide/securing-notifications/
- https://developers.openai.com/plugins/plugin-guidelines
- https://render.com/docs/free
