# Nanou Browser Agent AI MCP - private candidate

2026-12-14. Branch feat/private-oauth-reconnect; PR #14 draft. Separate from Android and installed services.

## Verified evidence
- 4ed5b05: 41 tools; CI 49165629247, 5/5.
- 68259a5: revision-safe append/replace/line reads; 44 tools; CI 49208399281, 5/5.
- 6376438: reviewed Python bridge and gateway; 45 tools; CI 49208883041, 5/5, 219 regression + 1 real MCP/Chromium test.
- Low-memory candidate: 47 targeted local tests passed. Full CI required for this revision.
- Neon little-night-25426056 / private-dev: dedicated schema initialized. Managed restricted runtime authenticated via Neon SQL. Former unconfigured role preserved as NOLOGIN. Direct verify-full TLS, encrypted save/reopen and restore drill pending.
- Render events: five OOM failures at 512 MiB on Dec 12-13. Resource admission reduces pressure, not a proven deployed fix. Auth0 dashboard requires owner login; OAuth refresh cause unproven.
- Installed Agent 20 tools and Interactive Preview 25 tools remain unchanged.

## Remaining gates
Secure candidate environment, hosted TLS/storage smoke and restore, dedicated reviewed-worker host and security review, actual OAuth refresh, private deploy and connector rescan. Binary transfer, coding/build, document/media, session/checkpoint capabilities remain backlog. 100 tools is a proposed roadmap, not official GPT Work count or parity.
No merge, production changes, Papi changes, public release or paid upgrades.

## GitHub development extension — PR #15
Branch feat/github-dev-execution. Baseline 236cca1: private QA 49262414238 (5/5); CodeQL 49262414548 (scan completed, SARIF artifact 16739471378; findings not reviewed); portable QA 49262414386 (Ubuntu x64, ARM64, Windows and source archive passed; macOS cancelled, no steps or available job logs; cause unknown). Exact candidate adds five read-only public CI metadata MCP tools; tests and connector activation remain pending for new HEAD. No general task execution in Actions.

- 8c65ea6: 50 source tools; private QA 49267515667 5/5 (226 regression + 1 MCP/Chromium); portable QA 49267515802 5/5 including macOS; CodeQL 49267515762 passed, downloaded SARIF 16740941749 reviewed: 0 results. No deployed activation.
- Development control candidate adds guarded owner-local dispatch, independent authenticated completion webhook and CI worker image packaging. New exact-head tests pending. Default branch registration, scoped token, separate TLS receiver, actual delivery/dispatch and publication remain unverified. No production or paid changes.

- f99f458: all 12 CI jobs passed including CodeQL run 49268671053 (scan execution, findings not yet independently inspected for this SHA). New manual-dispatch registration revision pins the known passing reusable workflow and extends the private CI path filter. Registration and authenticated dispatch must be verified separately; no deployed activation.

- 292bd32: private QA 5/5 and CodeQL execution passed; portable Linux x64/ARM64, Windows and source archive passed, macOS queued at last inspection. Default branch registration 008227b active. A manual-only Linux validation now uses an independent concurrency group so it does not cancel the automatic multi-OS gate; new exact-head verification pending. Hosted QA source/restore both contain one 258-byte ciphertext; database-side SHA-256 digests match. This is a read-only snapshot comparison, not proof of TLS, decryption or full restore. Do not overwrite those snapshots.

- Session continuity patch: bounded opt-in idle TTL, single live-context reattachment, explicit panel resume and regression tests. Existing private preview deployed at b669b12; no changes to old connectors. CI and hosted rollout remain separate. OAuth provider configuration and actual client refresh remain unverified.

- Browser-first UI candidate: simplified French toolbar, large viewport, no example default URL, one-shot automatic attach and image refresh after successful actions, active-tab URL sync, advanced menu, negotiated fullscreen. Existing browser guard and auth unchanged; no live-video/takeover claim. Exact CI and deployed host acceptance pending.

- Dedicated encrypted profile candidate: separate restricted PostgreSQL slot, owner-only explicit save/restore/revoke routes, exact-origin state validation, no MCP state exposure, restore into a new context. CI includes real PostgreSQL plus synthetic Chromium storage restoration via the local encrypted vault adapter. Disabled by default; no live DB/real profile provisioned. Network isolation, actual hosted TLS, secure owner UI, OAuth migration and real ChatGPT linking remain gates. Auth0 dashboard still requires login; stable connector unchanged.

- Private connector pilot package created and read back as workspace PRIVATE, exact candidate endpoint, no embedded credentials. Server accepts canonical provider-generated 256-bit base64 token format in addition to existing URL-safe format. No token provisioned or enabled; old connector retained. CI and reviewed free-only secret-manager plan, official user linking and real tools/list remain required.

- Bounded panel recovery candidate: preserve session ID on temporary transport errors, single safe-read retry, never replay writes, report ambiguous outcomes, explicit expired ID rejection, actual synthetic authenticated reconnect test. Deployed private token c836fe1 remains live; the private pilot has not completed owner linking. Render cold-start was observed, latest external health recovered. No new paid/prod changes.

## Consolidated development gate - 2026-12-15
- Baseline 9799dd9: Private QA 49397549384 (5/5; 248 Python regressions), CodeQL 49397549307 (SARIF reviewed, zero findings for that scan), Portable 49397549437 (6/6 after targeted macOS runner retry; original cancellation had a hosted-runner capacity annotation). CI Worker image archive exists; hosted worker is not provisioned. Local synthetic PostgreSQL verified TLS verify-full, read-only restricted runtime and slot, wrong-hostname and plaintext rejection, cleanup. Not a hosted profile DB test.
- Live OAuth Preview still b304048c with 50 source tool declarations, host inventory 25. Existing workspace app has nanou:mcp grant; refresh and real OAuth renewal unverified. No dedicated profile DB in Neon private-dev. Source-only redirect hardening candidate: one fetch without retries/redirects, reject all 3xx, exact HTTPS origin and public host checks retained. Fifteen helper unit tests passed locally; loopback Chromium network regression blocked by the local browser administrator policy and added to existing CI. Exact new-commit CI and independent egress, memory/cookie compatibility, human consent and hosting gates remain mandatory; profiles stay disabled. No production or public activation.

## Hosted profile provisioning and independent packaging — 2026-12-15
- Baseline 9e00445: 267 Python regressions and Private QA 5/5 PASS (49529770958), CodeQL scan PASS (49529770955). Portable run 49529770933: macOS cancelled again before any step; Linux/ARM64, Windows and source archive PASS; Worker packaging skipped because it depended on the entire portability matrix. Separate Private QA worker execution already PASS at this SHA. Candidate makes Linux image packaging depend on source-package rather than macOS and adds an explicit final gate requiring every matrix, source and worker result to succeed. Local YAML structural check and 64/64 aggregate status combinations passed; new exact-head CI pending. No test, matrix OS or security requirement removed.
- Profile database and restricted NOLOGIN role provisioned in Neon Free private-dev; exact migration applied. TLS endpoint CA/hostname and TLS 1.3 verified externally. Owner-only synthetic transaction tested copy/restore, invalid-length rejection and rollback to empty slot. Workspace runtime denied CONNECT/schema usage. See PR comment 7738322581. Authenticated runtime TLS, credential/key transfer, independent egress, durable encrypted restore after restart and owner consent remain required. Profiles OFF. No deploy, merge, production or public change.

- Browser panel candidate adds local capture zoom (100/150/200%), literal visible-text occurrence count, and three bounded viewport presets using existing MCP tools. Host partial-inventory mode disables advanced controls; no coordinate click, secret input, streaming, new server tool, or live rollout. Regression cases added; final integration validation deferred until remaining implementation is consolidated.

- Generated-file analysis candidate adds four read-only MCP operations (54 source definitions): text statistics, bounded unified diff, CSV record profile and JSON structure profile. Uses existing opt-in workspace, no host paths, binary import or new privileges. Targeted tests and exact MCP inventory/SQL read-only regression included; final integration deferred. Host inventory not changed.

- Panel continuity candidate retries initial handshake once on explicit transient gateway status; silent timeout and authorization denial do not replay. No change to OAuth token expiry, scope, host inventory or live deployment. Targeted panel QA only; general validation remains deferred until implementation complete.

- Panel recovery candidate 45b9e6f promoted after exact Git blob hashes and 21/21 Node panel regression tests via Mada Commander (job a0096907-64d0-4983-8722-a4a09944ec84); branch ref reopened and verified. No live deploy.
- Browser disconnect recovery: confirmed dead Chromium no longer consumes the low-memory capacity slot, stale session IDs and pending login approvals are invalidated before capacity and explicit lookup. Pure helper 4/4 PASS; real Chromium synthetic restart regression added, final integration deferred. No live profile restore, OAuth renewal or external browser restart.
