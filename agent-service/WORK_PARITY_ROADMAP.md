# Nanou Browser Work-style capabilities - development roadmap

Target: 92 proposed tools (25 existing + 67 proposed), not a claim of parity
with another product's private APIs. This branch does not change the deployed
owner preview, plugin visibility, merchant credentials or production.

## Delivery state

- 25 tools remain installed in the existing owner preview.
- 7 new development MCP tools: browser_tabs_list, browser_tab_create,
  browser_tab_switch, browser_tab_close, browser_reload, browser_find_text,
  browser_resize_viewport. Total source tool definitions: 32.
- Interactive panel supports explicit managed tab listing, opening, switching,
  closing and GET-style reload. It clears prior screenshots/form state when
  switching tabs. Page-change approval revocation remains owner-scoped.
- PostgreSQL sandbox billing backend reuses the previously tested ledger,
  dashboard and ownership contract. Dedicated schema and database name,
  transactional advisory lock, idempotent sandbox settlement, concurrent quota
  cap and reopen tests. It is not imported by the hosted service.
- Public tenant gate explicitly classifies all 32 tools. Newly introduced
  multi-tab actions are disabled in the sandbox gate until real per-tenant
  ownership enforcement and active-run coordination are integrated.
- No public live-streaming, filesystem, cloud-computer, agent scheduling or
  credential storage endpoints are enabled by these changes.

## Remaining proposed tools (60; not implemented by this delivery)

| Track | Tools | Mandatory dependency |
|---|---|---|
| Navigation | browser_forward, browser_history, browser_hover, browser_drag, browser_click_coordinates | Proven bounded context/history; no POST replay, blind consequential clicks or drag bypass |
| Live/manual | browser_live_view, browser_takeover, browser_release_control, browser_event_stream | Authenticated short-lived UI channel, manual lease and agent exclusion, event redaction |
| Profiles | browser_login_request, browser_login_status, browser_profile_create, browser_profile_list, browser_profile_save, browser_profile_restore, browser_profile_revoke, browser_clear_site_data | User-approved login/consent, encrypted per-owner storage and exact HTTPS origin; no raw state in model output |
| Files | browser_upload, browser_download, file_list, file_read, file_write, file_create, file_move, file_copy, file_search, file_info, file_edit, file_archive, file_extract | Private per-user workspace, explicit grant, bounded transfers, path and link checks, malware/archive validation, review of mutations |
| Compute | terminal_execute, terminal_status, terminal_stop, code_execute, process_list, build_project, run_tests, git_status, git_diff, git_commit | Separate authenticated isolated worker with CPU/RAM/time/egress budgets; no shared host shell or home directory |
| Agent | agent_plan, agent_pause, agent_resume, agent_progress, agent_history, agent_checkpoint, agent_retry, agent_schedule, agent_subtask, agent_approval_request, agent_approval_status | Durable tenant-scoped jobs, explicit recovery without replay, cancellation, metering, concurrency and human approval |
| Connectors | connector_list, connector_status, connector_tools_list, connector_invoke | User-granted credentials per connector/tenant, action-specific scopes and confirmation; no arbitrary connector URL or shared token |
| Artifacts | document_create, spreadsheet_create, presentation_create, pdf_create, artifact_export | Bounded isolated artifact worker, safe file references and output validation |

## Public P0 gates

1. Separate public OAuth resource and tenant identity validation. Existing owner
   tokens and server-wide saved credentials must not be valid public privileges.
2. Bind session/run/profile/workspace ownership inside the actual operations,
   not only a pre-dispatch table. Review stale identifiers, concurrency, queued
   runs, profile restore and browser context isolation.
3. Connect an approved dedicated database and deploy a metered public runtime
   only after independent review. The new PostgreSQL sandbox backend uses a
   global advisory transaction lock and short-lived connections for correctness
   testing; scalable production needs bounded pooling and finer-grained locks.
4. Implement manual takeover before allowing interactive login; prevent agent
   action and screenshots during secret entry. Keep credentials and OAuth
   consent out of model prompts and logs.
5. Keep one-credit-per-attempt policy tentative for complex operations. Batch,
   autonomous and compute resources require additional bounded accounting.
6. Separate Papi sandbox shop/keys, authenticated checkout read-back, refunds
   and reconciliation. Free 1,000/month and Pro USD 5/month remain the target;
   confirm the MGA quote and actual renewal rules before a commercial launch.
7. Validate all new tools on real isolated Chromium and the target MCP host.
   Do not equate source tool count, synthetic unit tests or MCP discovery with
   installed live capabilities.
8. Finish terms, privacy and abuse controls; review and obtain publication
   approval. No auto-deploy to the existing owner preview.

## Verification notes

Baseline 80f4116: 198 Python tests passed under Debian Python 3.13.5.
The previous Android Termux hardlink/MCP import failures are environmental.
A test-only PRoot compatibility invocation resolved the earlier tracer
assertion; no browser or hosted security setting was changed.

The PostgreSQL 18.2 test cluster was created under a private, separate local
directory; TCP listening disabled, only a private Unix socket, synthetic
accounts and payment data. The test process stopped that cluster afterward.
First integration exposed a PostgreSQL ambiguous upsert column. Qualifying
monthly_usage.used fixed it without changing credit semantics. PostgreSQL
integration and SQLite commercial contract: 34 passed.

The new navigation regression initially exposed outdated credential-route
mock fixtures lacking a lock and stable identity. Fixtures were updated to
mirror BrowserSession; assertions and auth gates remain. Added a test that
rejects a replaced session after DNS validation. Targeted Debian credential,
navigation and tenant policy suites: 42 passed. JavaScript MCP panel: 1 passed.

Full supported-environment regression and final code/remote ref verification
are recorded at delivery. Real Chromium E2E is still required; no installed
browser binary was found in the tested environment.

Final regression for this delivery: Debian Python 3.13.5, 208 passed,
3 skipped (dedicated database tests; separately executed and passed all 3),
1 existing Starlette/httpx deprecation warning; JavaScript panel 1 passed.
Database integration plus SQLite commercial tests: 34 passed. Source
syntax, MCP inventory (32), targeted staged-diff checks and clean working
tree verified. No real Chromium E2E, Docker image build or deployment.

## Public sandbox runtime follow-up

See PUBLIC_RUNTIME.md. The separate stateless MCP factory integrates verified
multi-user JWT identity, per-account browser pools, durable ownership and
metering for eight existing tools. It is not mounted in the owner app and is
not a deployment. The public sandbox subset deliberately excludes write,
credential, agent, profile and filesystem tools. The owner preview and its
32-tool development inventory are unchanged. Actual provider setup, approved
isolated Chromium runtime and real browser E2E remain outstanding.

## Persistent profile and manual-control foundation

See PUBLIC_PROFILES.md for tenant-scoped encrypted profile persistence,
key rotation, scoped one-use permits, and the manual lease gate that
blocks model operations and closes the context on release or expiry.
These are internal components only. Actual login UI, streaming, input,
live Playwright capture/restore and real browser tests remain launch gates.

## Synthetic human console follow-up

See HUMAN_CONSOLE.md for the opt-in HTTP console and profile capture/restore
workflow, host and human-session separation, form consent and replay checks.
Actual provider integration, isolated Chromium worker, live browser E2E,
visual QA and public release remain outstanding. The public MCP inventory
and existing preview remain unchanged.

## Virtual workspace and human file transfers

See PUBLIC_WORKSPACE.md. Eight additional optional public-sandbox MCP
tools implement logical file list/info/read/create/write/copy/move/search.
The human console supports bounded upload/download, independent temporary
grants, and explicit revision-checked removal. Default public factory
still exposes eight browser tools; the optional composed sandbox exposes
16. No host paths, shared desktop, live deployment or actual browser
file-picker transfers are added. The original owner source inventory
remains 32 and the installed preview remains 25.

## Durable static coding jobs and reports

See PUBLIC_JOBS.md. The optional public sandbox now has 24 tool
definitions (8 browser, 8 virtual workspace, 7 job controls, 1 report
export). The new application-lifetime scheduler checks exact authorized
file revisions, reserves credits atomically, checkpoints static
diagnostics, and supports pause/resume/cancel and reopen. Reports export
to Markdown/JSON for human download. This is a bounded deterministic
static-check agent, not an arbitrary coding or LLM agent. The existing
owner source remains 32 tools; installed preview was last verified at 25.
Actual command/code execution, builds, runtime tests, Git operations,
multi-connector orchestration and native document generation remain
unimplemented. Do not deploy before the existing launch gates pass.

## Native artifact follow-up

See PUBLIC_ARTIFACTS.md. Four more optional sandbox tools generate
bounded DOCX/XLSX/PPTX/PDF bytes with fixed native libraries. The
fully composed development sandbox registers 28 tools (8 browser,
8 workspace, 8 job/report, 4 native artifacts). The default
sandbox and hosted owner preview remain unchanged. Real format
round-trip tests were executed separately from synthetic MCP
authorization/ledger tests. No cloud execution or public deployment.

## Standard GitHub-hosted Linux development gate

See HOSTED_CI.md. The new Ubuntu workflow is intended to validate full
PostgreSQL/native-artifact regression, real sandbox-enabled Chromium with
synthetic page fixtures, and a local owner Docker build. It does not
replace the self-hosted workflow, deploy a service or provision a public
execution worker. Actual GitHub Actions job results are required as evidence.

## Local connector orchestration and integrated real-browser gate

See PUBLIC_CONNECTORS.md and HOSTED_CI.md. The optional local directory
adds four connector operations and fixed read-only dispatch through the
same authenticated browser/workspace/job modules. Fully composed
development inventory is 32 tools; external MCP connectivity remains
unimplemented. The hosted Chromium job now includes an actual HTTP/MCP
human-control and encrypted-profile roundtrip test in addition to the
adapter-level test. Results require verification at the exact commit.

## Zero-budget cloud candidate

PUBLIC_CLOUD_GATEWAY.md documents the optional authenticated cloud gateway,
PostgreSQL global/day/account budget, and four new synthetic probe tools.
The fully composed development MCP inventory is 36 (32 existing plus
four cloud probes); the owner and installed live preview are unchanged.
Cloud provider access remains gated off in the checked-in configuration.
No real public cloud execution worker or arbitrary coding is provided.

## Project-neutral mission composition

PUBLIC_GENERALIST.md specifies three optional mission tools for capability discovery, ordered dependency execution, typed evidence and durable no-replay status. No project-name registry or hard-coded business workflow. This is caller-planned composition of existing authorized modules, not a new autonomous model or arbitrary shell. The fully composed source candidate gains three tools; installed preview and production are unchanged.
