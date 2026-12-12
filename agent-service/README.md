# Nanou Browser Agent Service

This is the primary Nanou Browser web service. It provides a browser-based control page at `/`, a public non-secret readiness probe at `/healthz`, a remote Streamable HTTP MCP endpoint at `/mcp`, and authenticated REST status endpoints. It is designed to be called by a compatible MCP client (including eligible ChatGPT custom-app connections), not distributed as an Android APK.

## Capabilities

- Creates isolated Playwright Chromium sessions and returns session IDs.
- Searches web/news/research-oriented results with day/week/month/year filters and source links; fetches up to ten public pages concurrently through Chromium and returns each title, visible text, and extracted links.
- Exposes navigation, snapshot, click, form fill, keyboard, wait, back, screenshot, and session-close tools over MCP.
- Adds browser_form_controls (metadata only, never field values), browser_select (dropdown by label), browser_check (checkbox/radio), and browser_scroll (bounded pixels). These are implemented in source; the connected ChatGPT plugin only receives new tools after the updated MCP service is deployed and re-discovered.
- Offers an optional asynchronous autonomous runner using an OpenAI-compatible model endpoint. A connected ChatGPT LLM can also orchestrate the direct MCP tools without configuring a second model key.
- Uses bearer authentication for all browser-control endpoints, blocks non-HTTP(S) and private/local destinations, limits sessions/runs, and stops before high-impact operations such as payments, purchases, account deletion or irreversible submission.

## Environment variables

- `NANOU_AGENT_API_KEY` — required bearer token for MCP and REST control endpoints; fails closed when missing. Store only in hosting secrets.
- `NANOU_LLM_API_KEY` — required for the server-side autonomous runner used by the web control page; direct MCP primitives do not need this second model key.
- `NANOU_LLM_BASE_URL` — OpenAI-compatible endpoint; default `https://api.deepseek.com`, while Render Free preview sets `https://openrouter.ai/api/v1`.
- `NANOU_LLM_MODEL` — model name; default `deepseek-chat`, while Render Free preview sets `openrouter/free`.
- `NANOU_MAX_CONCURRENT_RUNS` — optional async-run execution limit (1–5); default `3`; preview uses `1`.
- `NANOU_MAX_QUEUED_RUNS` — optional pending-run queue limit (0–100); default `10`; preview uses `4`. Requests beyond the running-plus-queued capacity receive HTTP `429` with `Retry-After`.
- Completed, failed and cancelled run records are pruned to the latest 100 entries.
- `NANOU_MAX_SESSIONS` — optional browser-session cap (1–8); default `8`; preview uses `1` to reduce memory pressure.
- `NANOU_BROWSER_CDP_URL` — optional loopback-only Chrome/Opera DevTools endpoint for local tests. Never expose a CDP port publicly; otherwise the service launches Chromium itself.
- `NANOU_DATABASE_URL` — optional PostgreSQL connection URL stored only in the host secret store. When configured, queued/running/completed run records and results persist across service restarts; without it, history remains process-local. The queue/concurrency semaphore remains process-local, so keep the preview to one service instance.
- `NANOU_RUN_RETENTION_DAYS` — history retention (1–30 days, default 7); the store also caps retained rows at 500.
- Persisted content is minimized and redacted: no cookies, session IDs, page traces, URL query strings, or detected secret-like values. Secret detection is best-effort; do not enter passwords, OTPs, seed phrases, or API keys in task prompts.

## Interactive MCP App (source preview)

The tool browser_open_ui advertises _meta.ui.resourceUri =
ui://nanou-browser/control.html (and the ChatGPT compatibility field
openai/outputTemplate). The authenticated resources/read response supplies
browser_ui.html with the MIME type text/html;profile=mcp-app. The self-contained
HTML uses JSON-RPC ui/initialize and tools/call over the sandboxed host bridge.
There are no external script/CDN dependencies and no service secrets in the iframe.

It offers open/navigate/snapshot/screenshot, label/CSS-based fill and click,
form-field metadata, dropdown/radio/checkbox controls, scrolling, and close.
Each action passes through the existing authenticated server tools and their
high-impact protections. **This is a manual screenshot-refresh panel, not
a live video stream or interactive remote desktop**, and it is not proof
of host rendering until the deployed /mcp connector is rediscovered and
browser_open_ui displays inside the intended ChatGPT workspace.

No passwords, API keys, OTPs, cookies or private page content are stored
in the UI, and website text is rendered only through safe text nodes.
A host may deny tool calls or lack Apps support; plain-text MCP tools continue
to work even when the view cannot be mounted.

## Next security-gated capabilities

- Persistent authenticated browser profiles require a user-scoped,
  encrypted-at-rest store (not plaintext Chromium storage_state files),
  narrow HTTPS origins, expiration/revocation, audit logs and explicit
  owner login/MFA consent. This version does **not** persist auth sessions
  across restarts and does not auto-submit credentials.
- Filesystem/code/build access must run through a **separate**
  owner-authorized local workspace/Mada Commander companion with
  strict root allowlists, read/write permissions, path traversal
  protections, validation, patch/diff previews and command allowlists.
  Never mount the user's home directory into the public browser cloud
  process or give the browser agent unrestricted shell access.
- APK compilation requires a separate isolated build runner; Android
  source in this repository is not the requested cloud-browser deliverable.
- Plugin tool visibility must be verified in the ChatGPT host, not
  inferred from GitHub CI success. Deployment, merging, publication,
  secret changes or account-level auth changes need explicit approval.

## Owner-scoped OAuth for ChatGPT preview

The existing API bearer token remains mandatory for owner REST operations.
An optional OAuth resource-server adapter accepts only signed RS256/ES256
access tokens issued by a separately trusted OAuth authorization server to
the exact MCP resource, one authorized owner subject, one registered client
and one scope. It exposes RFC 9728 protected-resource metadata and an
appropriate Bearer challenge, but does not implement or impersonate an
authorization server. It rejects wrong issuer/audience/owner/client/scope,
expired tokens, tokens with lifetime over one hour, symmetric algorithms,
and untrusted signing keys. OAuth tokens cannot call the REST credential
approval endpoints. The current preview is single-owner, not multi-tenant.

Configure **all** of these only in the isolated preview host, after the
owner has selected a trusted authorization provider:

| Host variable | Meaning |
| --- | --- |
| NANOU_OAUTH_ISSUER | Exact HTTPS issuer from the trusted provider metadata |
| NANOU_OAUTH_JWKS_URL | Provider's public JWKS HTTPS URL on the issuer origin |
| NANOU_OAUTH_RESOURCE | Exact preview HTTPS endpoint ending in /mcp |
| NANOU_OAUTH_OWNER_SUB | Immutable subject of the authorized owner |
| NANOU_OAUTH_CLIENT_ID | Exact authorized ChatGPT OAuth client identifier |
| NANOU_OAUTH_SCOPE | Dedicated MCP permission, e.g. nanou:mcp |

The provider must support OAuth authorization-code + S256 PKCE and a
ChatGPT-supported client identification/registration method, consent,
the exact resource audience and the configured access-token scope.
It must include a signed client_id or azp, sub, scope, iss, aud, iat,
exp, and publish a signing key with a unique kid. Do not accept ID tokens,
unscoped access tokens, or a broad third-party API audience.
Do not copy credentials into chat, Git, screenshots, logs, or tool output.
The owner performs provider sign-in, MFA, consent and any required client
registration. Incomplete or invalid configuration disables OAuth without
weakening legacy bearer protection. Signing-key retrieval is bounded,
HTTPS-only, redirect-free and cached. No tokens or user claims are stored
by the verifier.

Validation before calling the preview ready:
1. Confirm the actual registered issuer metadata, S256, callback URI and
   client settings against the current ChatGPT management page.
2. Check public protected-resource metadata and 401 challenge.
3. Verify actual issuer/audience/owner/client/scope signature validation
   and authenticated MCP initialize, tools/list and resources/read.
4. Verify browser_open_ui and harmless control actions inside ChatGPT.
5. Confirm REST owner approvals remain protected.

Provider provisioning/consent is a distinct gate; unit tests with generated
keys do not prove a live ChatGPT connection. Do not use an authorization
provider or database belonging to another Nanou project.

## Scoped saved browser credentials

Nanou Browser can optionally fill a saved website login without exposing the username or password to the AI model. Configure each credential only in the hosting provider's protected environment/secret settings; never place actual values in Git, this README, a browser task, issue comments, screenshots or ChatGPT.

For credential ID `GITHUB`, configure these five variables in the host secret store:

- `NANOU_CREDENTIAL_GITHUB_ORIGIN` — exact HTTPS origin only, such as `https://github.com` (no path, query, fragment or embedded username/password).
- `NANOU_CREDENTIAL_GITHUB_USERNAME` — account username/email.
- `NANOU_CREDENTIAL_GITHUB_PASSWORD` — account password.
- `NANOU_CREDENTIAL_GITHUB_USERNAME_SELECTOR` — owner-configured CSS selector for one visible text/email input.
- `NANOU_CREDENTIAL_GITHUB_PASSWORD_SELECTOR` — owner-configured CSS selector for one visible password input.

IDs use uppercase letters, digits and underscores. Each configured credential is restricted to its exact HTTPS origin; the hostname is checked against public DNS at use time. The MCP tools `browser_credential_status` and `browser_fill_saved_login` expose only ID/origin metadata and a fill operation. They never return the credential values, accept arbitrary selectors from the model, click Submit, or press Enter. Incomplete or invalid credential configurations fail closed.

Each use now requires a separate one-time owner approval: create the browser session, open the Nanou Browser control page, enter the session ID and saved credential ID in **Approve one saved login**, and click the approval button. The approval is bound to that exact session/credential pair, expires after 90 seconds, and can be consumed once. The MCP fill tool refuses to type unless this approval exists. Do not configure or automate one-time passwords, MFA/recovery codes, banking/payment credentials, or credentials for sites you do not control or have permission to access. The website necessarily receives the values when its configured login fields are filled; use this only for trusted origins. Website scripts may react to input events, so the fill tool does not guarantee the remote page itself will refrain from reacting.

API keys and service bearer tokens remain server-side environment secrets for fixed service integrations. The AI model cannot enumerate or read arbitrary process environment variables. New API integrations must be added as narrowly scoped server-side operations with fixed destination allowlists, least-privilege tokens, response redaction and separate approval for writes.

## Local development and tests

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r agent-service/requirements.txt
playwright install chromium
python -m compileall -q agent-service
PYTHONPATH=agent-service pytest -q agent-service/tests
export NANOU_AGENT_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn server:app --app-dir agent-service --host 127.0.0.1 --port 8080
```

Keep the server bound to loopback during local tests. The `/` page sends its token only in the Authorization header and keeps it in memory, not local storage.

## Render free preview

The repository root `render.yaml` configures `nanou-browser-agent` from the root `Dockerfile`, a generated `NANOU_AGENT_API_KEY`, one concurrent autonomous run, one browser session, and `/healthz` health checks. It defaults the web control page to OpenRouter's `openrouter/free` model and prompts for `NANOU_LLM_API_KEY` during initial Blueprint setup. Render Free service creation still requires the owner to authorize Render to access this repository; source code cannot grant that account permission. Do not claim the service exists until a Render deployment with a public HTTPS hostname is visible and the health/auth/MCP probes pass.

After deployment, obtain the token through Render's protected environment UI and configure it in the MCP client as bearer authentication. Never post it in ChatGPT, issues, logs, screenshots or commits. `NANOU_LLM_API_KEY` is optional and should only be enabled when the separate server-side autonomous runner is needed. Without it, an external ChatGPT/MCP-capable LLM can orchestrate direct browser tools.

**Preview limitations:** free instances can sleep and Chromium can exceed the 512 MB memory budget. Browser sessions remain process-local and are invalidated on restart. With `NANOU_DATABASE_URL`, run history/results persist; queued/running jobs are marked `interrupted` on restart and are never replayed automatically. Without the database secret, run history remains in process memory. Do not call it production-ready until memory, cold start, restarts, free-tier sleeping and session behaviour have been tested.

## Free-only web UI operation

The web control page's autonomous task endpoint needs `NANOU_LLM_API_KEY`. The Render Blueprint uses OpenRouter's OpenAI-compatible API (`https://openrouter.ai/api/v1`) and the `openrouter/free` router by default. OpenRouter currently prices this free router at $0 per prompt/completion token; its Free tier is capped at 50 free-model requests/day and 20/minute, subject to upstream provider availability. See [official router details](https://openrouter.ai/openrouter/free/) and [pricing/limits](https://openrouter.ai/pricing).

Create a key at [OpenRouter API Keys](https://openrouter.ai/settings/keys) and place it only into Render's protected `NANOU_LLM_API_KEY` prompt/Environment settings. Never commit it or paste it into ChatGPT. Do not purchase credits or select a paid model. This provides a no-cost model path for the hosted Nanou Browser website, but it does not unlock full custom MCP access on a ChatGPT Free account.

## ChatGPT custom-MCP connection

Connect a public HTTPS endpoint ending in `/mcp`, configure bearer authentication, scan tools, then verify both MCP `initialize` and `tools/list` followed by a harmless browser-session/navigation/snapshot/close flow. A local service and a passing unit suite do not establish ChatGPT connectivity.

Current OpenAI guidance: https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt. Check plan eligibility before promising direct use: Free accounts are not listed for custom MCP connections; Pro is limited to read/fetch permissions; full browser-control capabilities require a supported full-MCP account/workspace. Respect these restrictions; do not try to bypass them. The optional server-side model key does not turn a normal ChatGPT subscription into an API key.

## Safety

Treat website content as untrusted. Do not bypass logins, MFA, CAPTCHAs, paywalls, anti-bot controls or site access restrictions. Require user confirmation for high-impact actions. Keep cookies and bearer/model keys secret. Never expose browser remote-debugging ports. Preserve SSRF/private-network blocking and all authentication/confirmation guards.
