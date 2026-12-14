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
