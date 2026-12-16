# Private MCP connection continuity (candidate)

## Verified baseline, 2026-12-13

- Existing owner service uses bearer authentication; the OAuth Interactive
  Preview is a separate Render service. Both remain private and auto-deploy off.
- Preview protected resource metadata: HTTP 200, exact /mcp audience,
  advertised API permission nanou:mcp. Auth0 discovery: HTTP 200, advertises
  refresh_token grant and offline_access scope. Unauthenticated MCP: HTTP 401
  with resource metadata challenge. These probes do not prove the actual
  client/API refresh grant is enabled or a refresh token was issued.
- Existing access-token validator requires valid signature, issuer, audience,
  client, owner, scope, and expiry with at most 3600 seconds lifetime. Do not
  weaken it. Browser session idle cleanup is independent (30 minutes).
- Render Free can sleep after 15 minutes of inactivity. An HTTP timeout or
  browser session expiry is not proof of OAuth expiry.
- The authenticated Auth0 dashboard is not available (login required);
  provider/client configuration and the observed ChatGPT reconnect cause
  remain unverified. Never access or log tokens to diagnose this.

## Opt-in renewal negotiation

This candidate introduces NANOU_OAUTH_REQUEST_OFFLINE_ACCESS=true.
It is OFF by default. With the flag, resource metadata and the challenge
advertise nanou:mcp plus offline_access. offline_access never grants tool
access by itself. The access-token expiry, all existing identity checks,
and the owner's API bearer boundary remain unchanged.

Before enabling: inspect the exact dedicated Auth0 API's Allow Offline Access
and the exact registered ChatGPT client's authorization-code / refresh-token
grants; verify bounded, rotating refresh tokens and revocation are supported
without tenant-wide changes. Preserve the existing client identity. Do not
grant broader API permissions or disable expiry. Keep credentials in Auth0
and ChatGPT's secure connection store. Obtain any new consent through the
official linking UI, then test a real refresh after access-token expiry,
including wrong-owner rejection and stable resource identity. ChatGPT as the
OAuth client owns refresh storage and exchange; the resource server cannot
guarantee host-side renewal by metadata alone.

No live service, Auth0 tenant, plugin permissions, payment receiver or
public launch is changed by this candidate. Verify CI before authorizing
the exact private preview deployment. Restore default configuration if
provider grant or reauthorization fails. Do not keep Render awake using
artificial traffic or spend money without approval.

References:
- https://developers.openai.com/plugins/build/auth
- https://auth0.com/blog/secure-and-deploy-remote-mcp-servers-with-auth0-and-cloudflare/
- https://render.com/docs/free
- https://help.openai.com/en/articles/20001280-using-cloud-browser-in-chatgpt

## Owner-only opaque API-key alternative

The private-preview candidate optionally accepts a separate high-entropy
opaque API token on the exact /mcp route, not an everlasting OAuth JWT.
NANOU_PRIVATE_MCP_TOKEN_ENABLED must be exactly true and the separate
NANOU_PRIVATE_MCP_TOKEN must be a 43-128 character URL-safe token generated
with a cryptographic RNG (at least 32 random bytes), stored only in the
hosting secret manager. It must not equal the existing REST owner key.
Do not put it in source, logs, URLs or chat. By default it is disabled.
The token remains valid until the operator disables, removes or rotates it;
OAuth signature, expiry, client and identity checks remain unchanged.
A valid existing owner service configuration is still mandatory. The token
never authorizes REST credential approvals, admin routes, or any new tool.
Reject duplicate Authorization headers and malformed non-ASCII credentials.

Only configure a distinct private API-key connection through the official
ChatGPT UI if that connection type is supported. Do not alter the existing
OAuth connection or reuse the privileged owner key as this token. The host
may still require reconnection; no server code can override its policy.
The stable original private service is not changed. Deploy only after
private-auth CI and explicit approval of the target. Review MCP tool-level
permissions before attaching this connection. Revocation must be tested.
No public release, arbitrary execution worker or payment changes.

## Private owner navigation candidate

Backport the seven existing, bounded advanced navigation tools from the
validated development branch 5b50330, without replacing the private preview
entrypoint or importing public billing/tenant configuration. The interactive
panel gains explicit managed-tab selection, switch, create, close, and GET
reload. A switch or close invalidates prior saved-login approval; only the
same session's managed tabs are selectable. The authorization route rechecks
the session identity under its lock after URL validation. The existing
private MCP candidate now declares 32 owner tools (25 + 7); the installed
preview still declares 25 until an approved deployment and client rescan.
This is not an arbitrary cloud terminal or a complete GPT Work replacement.

## Packaged release validation

The backported server imports advanced_navigation, so the previous owner
Dockerfile was incomplete. Copy that exact module into the image. The
private branch's CI builds the committed image without publishing it and
checks the actual import offline. A separate Linux job runs the full
private regression suite and an authenticated MCP initialization/list/call
flow through real Chromium, a fixed synthetic page, form editing, tabs,
viewport, screenshot, close and token disablement. This is a private QA
fixture, not live hosting, external authenticated browser login, indefinite
session survival or proof of safe arbitrary-code execution. No changes to
production configuration or deployed services.


## Low-memory Render recovery candidate

Render service event history shows five OOM failures with a 512 MiB limit on
2026-12-12/13. This is evidence of server restarts, not proof of OAuth token
expiry. The automatic low-memory profile (cgroup <=768 MiB or Render auto)
limits persistent sessions to one, explicitly managed tabs to two,
autonomous runs to one and one-off search/fetch concurrency to one. It refuses
to evict an active session or allocate a simultaneous temporary context, and
uses a smaller default viewport. The normal profile remains available on
larger hosts. No TLS, URL guard, credential, OAuth or permission checks are
weakened. These admission controls reduce pressure but cannot guarantee that
a heavy page fits within 512 MiB; actual deployed monitoring remains required.

## Session resumption candidate
A sole live owner context can be reattached by browser_open_ui() or browser_session_status() without a session ID. Ambiguous sessions are not selected automatically. No login state is extracted or exposed by resume. The panel offers an explicit Reprendre control, clears stale view data, and refreshes managed tabs. NANOU_BROWSER_IDLE_TTL_SECONDS is bounded 1800–28800 seconds, default 1800; this does not survive host restarts or prevent Render sleep. No keep-alive traffic. The current official ChatGPT custom MCP connection documentation supports OAuth, no-auth or mixed auth, not customer-provided static API keys; keep the optional private token disabled for ChatGPT unless host support is documented. Enable offline_access only with exact dedicated IdP client/API refresh grant and owner consent; preserve token expiry. The profile vault remains unintegrated and cannot be claimed restart-persistent.

## Browser-first MCP panel
Version 0.2.0 view: blank address until actual active tab metadata is available; use redacted URL returned by managed-tabs tool. One bounded attach on host initialization or a new explicit tool-result session; never auto-create a context or replay writes. Show a PNG automatically after attach, navigation, tab selection, reload and explicit actions; no polling/keepalive, no video stream. Main viewport occupies most of the panel; session ID and form/CSS controls are collapsed under Menu avancé. Fullscreen is negotiated only when host advertises it. Host connected is not website authenticated. User takeover and durable encrypted profiles remain separate gates; no arbitrary coordinate click or secret input channel is introduced. Add tests for attach/no-session, URL sync, tab switch, screenshot fallback, blocked actions and supported fullscreen. Real ChatGPT rendering requires deployment and installed connector rescan.

## Dedicated private connector pilot
OpenAI portable plugin packaging documents fixed bearer auth for non-public uses, while public remote MCP submissions and general ChatGPT custom OAuth connections do not support arbitrary static keys. The existing legacy workspace plugin uses api_key. A separate private pilot package was created and reopened via Plugin Creator (Plugin_d44046cf70588191ae081de42e9cfc55, release splugrel_6b200ed59dfc8191ab7decf6056c359d), pointing only to the existing Free Candidate 50 HTTPS endpoint; no credentials embedded. Host compatibility and installation/connection remain unverified. The provider generates a canonical 32-byte padded base64 secret, so the private token validator now also accepts only that precise format, while preserving previous URL-safe credentials, opt-in, owner-key separation, constant-time comparison and REST denial. Public health exposes only a configured boolean. Do not set the secret in Git or chat; plan a secret-manager generated dedicated value, review the exact Free plan before approval, and use the official secure connection UI once. No static token can prevent host policy expiry or Render cold starts; if private linking is unsupported, use the dedicated OAuth provider grant and actual refresh test.

## Bounded panel recovery and transport continuity
A new authenticated MCP handshake can reattach a still-live browser context, not create a new one. The panel distinguishes host/transport errors from confirmed absence and preserves a known session ID on failure. Only session status, managed-tab metadata and screenshot reads retry once, only on explicit 502/503/504 or a bounded timeout; no polling, keepalive or automatic write replay. After an ambiguous navigation/create/close failure it reads current state, reports the action unconfirmed, and does not resend it. 401/403 stop with an authorization-required status. Explicit expired IDs cannot refresh their idle clock. Tests include synthetic host faults and a new actual MCP transport session with the same private credential and real synthetic Chromium state. This does not perform OAuth refresh or recover cookies after a Render process restart. Stateless HTTP was not enabled: pinned Python SDK v1.30 has a reported stateless GET/SSE compatibility issue; treat a future transport mode as a separate host-compatibility gate.

## Canonical candidate compatibility
Keep the existing private OAuth Interactive Preview as the migration target; do not create another ZIP or delete legacy services. Candidate retains all 25 existing Preview tool names and input parameter contracts and registers 50 in total. Add explicit user-triggered host handshake recovery, exact active-tab metadata validation, confirmed closure, and port real mobile/desktop Chromium panel QA (360/430/1024px and 390px recovery). A separate signed synthetic OAuth MCP/Chromium test checks a renewed access token, unchanged live context, wrong owner/client/resource/expired/scope denial and REST-admin denial. This is not actual IdP refresh or ChatGPT host acceptance. Preserve exact existing Preview URL and OAuth client on any approved migration, verify the existing host connection and refresh grant first, and keep old deployment for rollback. No secret values read or moved; no automatic write replay, production, billing or visibility change.

## Partial host inventory compatibility
When the trusted parent responds to the managed-tabs read with explicit
JSON-RPC method-not-found (-32601), keep the basic browser view usable
by independently verifying the exact existing session ID and open state,
redacting status URL credentials/query/fragment, and fetching a screenshot.
Do not invent tab IDs or call advanced tab mutations in this mode. The user
can explicitly retry tab discovery after refreshing the existing connector.
Do not downgrade authentication denial, transient transport errors, invalid
tab metadata, or screenshot failure to missing-tab mode. The panel makes
no claim that host inventory was refreshed. Synthetic host and real Chromium
panel tests cover the compatibility path; actual ChatGPT host acceptance
remains a separate rollout gate.

## Automatic panel handshake recovery (candidate)
On initial ui/initialize, retry once after the existing 1.5-second backoff
only when the parent explicitly reports HTTP 502/503/504. A silent local
initialization deadline remains ambiguous and is not automatically replayed.
After the bounded attempt, use the existing manual panel reconnect control.
401/403 still require authorization; no credential is refreshed by this
panel and no browser write is repeated. No keepalive, host policy bypass,
or live deployment. This is separate from OAuth refresh and Opera CDP.

## Confirmed browser disconnect recovery
Before checking idle expiry, low-memory capacity or explicit session IDs,
discard handles only if the existing Playwright browser reports disconnected.
Revoke pending one-use approvals for those lost IDs. The normal creation
path can then launch a fresh browser/context; no automatic mutation replay,
cookie restoration or closing a remote attached CDP browser. A missing browser
reference or an exception during the connectivity probe is not treated as a
confirmed disconnect. Targeted pure helper tests passed; real synthetic
Chromium recovery and broader regression tests are added for final acceptance.
This does not repair OAuth refresh or an external CDP/Render service outage.
