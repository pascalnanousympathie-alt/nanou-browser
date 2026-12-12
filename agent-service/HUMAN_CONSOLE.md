# Synthetic human console - development only

This delivery connects the internal manual-control lease, encrypted profile
store and an opt-in HTTP console. It is not a hosted endpoint, a login
provider or a public plugin release. The existing owner preview and the
default public-sandbox entrypoint are unchanged.

## Human-only channel

The console factory requires a separate exact HTTPS origin and a single
dedicated synthetic-site origin. The explicit compose_sandbox_apps adapter
dispatches by exact HTTPS Host and keeps MCP and the console on separate
origins with one shared runtime lifecycle. No automatic deployment or
reverse-proxy configuration is included.

HumanSessions is a bounded process-local opaque session registry, not an
OAuth implementation. Only trusted server code, after independent verified
interactive authentication and immutable account mapping, may attach the
short-lived Secure, HttpOnly, SameSite=Strict host-only cookie. The MCP
principal and Authorization bearer headers are rejected by this human
boundary. There is no route to issue human sessions. Configure and verify
the independent authentication callback before any real use.

The server-rendered HTML panel has no scripts or external resources. It
requires the exact same Origin on form POSTs, limits request bytes and
field counts, rejects duplicate fields, uses one-use page CSRF tokens
and requires explicit confirmation for takeover, save, restore, release
and revocation. Responses use no-store and restrictive CSP headers.
Refreshing the page replaces outstanding form tokens; a rejected/failed
submission may require reopening the panel. Human cookies, tokens and
submitted values are not intentionally reflected in operation responses.

## Synthetic workflow

After an existing MCP-created test session is reserved with a human lease,
the console can refresh a bounded PNG frame, click within the viewport,
enter printable synthetic text or send an allowlisted key. Frames and
input values are not returned through MCP. The same runtime lock and
tenant/lease checks guard these operations.

A separately confirmed save captures state internally from the explicitly
enabled single-origin demo adapter and writes it through the encrypted
profile store. The UI receives only metadata. Restore loads approved
state internally, charges the sandbox session-creation credit and creates
a fresh private manual context rather than exposing the restored state to
the model. Releasing or expiring the lease destroys the browser context.
Revocation removes the saved row, not an already active external session.

The concrete Playwright adapter has an explicit human_demo_origin option
requiring exactly one approved test origin. It defaults to disabled.
Do not select an actual identity provider, payment portal or private
account as the synthetic origin. Real credentials, OTPs, payments and
personal information are outside this delivery. A fixed demo origin,
separate non-root Chromium worker, enforced egress controls and independent
review remain mandatory; application URL checks alone are insufficient.

## Remaining blockers

- No real human-auth provider/callback, HTTPS gateway or public route
  provisioned. The console factory is tested with a trusted synthetic
  callback and is not installed in the current plugin.
- No actual Chromium interaction or visual QA of this console. A native
  Chromium 149 binary exists on the Android/Termux test device, but the
  user-namespace probe returned Invalid argument and a 15-second direct
  headless smoke without --no-sandbox returned exit 124 with no DOM output.
  This does not establish the exact cause of the browser launch timeout.
  No sandbox bypass, shared desktop/CDP, or live account was attempted.
- No live stream, actual login, OAuth provider changes, network-isolated
  worker provisioning, upload/download or production rollout.
- Process-local session/lease lifecycle and coarse-grained runtime locking
  are development constraints. Production requires independent security
  and privacy review, resource budgets, a reviewed identity integration,
  browser E2E and appropriate audit/retention controls.

## Initial verification

Four targeted HTTP/MCP tests passed with synthetic signed JWTs, trusted
human-cookie issuance, fake browser adapters and a local SQLite ledger.
Coverage includes takeover, frame, click/text, encrypted profile save,
replay rejection, close, restore, revoke, CSRF/origin checks, rejection of
MCP auth, cross-tenant denial and explicit adapter opt-in. This is not
evidence of a real Chromium screen or real login.

## Final verification (2026-12-12)

- Targeted HTTP/MCP synthetic workflow: 4 passed, 1 existing warning.
- Full Debian Python regression: 246 passed, 10 skipped, zero failures,
  one existing Starlette/httpx deprecation warning. The 10 dedicated
  PostgreSQL tests were verified in the previous delivery, not rerun here.
- Existing JavaScript MCP panel: 1 passed, zero failures.
- Syntax and staged diff checks passed. Targeted secret/unrelated-project
  pattern scan found no match; this does not replace a security audit.
- No real browser E2E, live login, hosted route, deployment or payment action.

## Optional synthetic file workspace

See PUBLIC_WORKSPACE.md for the separately authorized virtual file page,
bounded multipart upload, attachment download, revision-checked removal,
temporary model read/write grant and revocation. The optional module uses
the same dedicated ledger and human session boundary; it is not enabled
in the default entrypoint or the hosted preview.
