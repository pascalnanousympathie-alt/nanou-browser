# GitHub development and portable execution

GitHub-hosted Actions are restricted to repository development, testing, packaging and release tasks. No arbitrary user jobs, remote shell, tunnels, long-lived services, browser credentials or customer data. See https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features.

## Candidate
The private QA workflow retains all five original gates and adds dependency caching. Portable development validation uses standard Linux x64/ARM64, Windows and macOS runners, fixed regression commands, workflow_call/dispatch and short-lived synthetic reports. It packages reviewed service source with a SHA-256 manifest. CodeQL generates a report without publishing alerts or granting write access. The devcontainer is for interactive owner development, subject to Codespaces quota; do not create a paid codespace automatically.

Manual dispatch and reusable callers require workflow discovery and appropriate branch/ref permissions; workflow_dispatch normally requires the workflow on the default branch. This candidate does not change the Android default branch. Push validation is available on this candidate branch.

## Provider separation
Keep the existing reviewed-worker HTTPS contract POST /v1/execute separate from CI. The existing private_worker_bridge.py is the portable client; configure its operator-controlled endpoint and separate credential to move between qualified dedicated hosts without changing MCP tool signatures. Do not route arbitrary MCP source through Actions, even for a single owner. Keep the current digest approval, network denial, timeout and cleanup controls. A general-purpose worker needs additional security review and isolation.

## Later activation (not enabled here)
- GHCR/Packages: publish only reviewed immutable images, using a separate approved release workflow, digest verification and scoped package write permission.
- Releases: signed/checksummed artifacts, explicit owner approval and separate release credentials.
- Dependabot: enable after confirming target branch and update policy; do not target the Android default by accident.
- GitHub API: use a repository-scoped installation for run/job/artifact read; permit dispatch only to fixed reviewed development workflows. No free-form command or secret inputs.
- Webhooks: verify HMAC and delivery ID, deduplicate, fetch authoritative run status, never execute payload commands.
- OIDC: configure cloud trust for exact repository/ref/environment; no permanent cloud key, no broad role.
- Service containers: existing real isolated PostgreSQL test remains the storage gate; Redis only when queue implementation requires it.
- Self-hosted runner: future isolated disposable host, never the browser or customer worker daemon; never run untrusted forks on personal devices.
- Codespaces: owner starts and stops within free quota; not a persistent application backend.

No release, package publication, deploy, paid resources or live credentials are authorized by this change. Do not claim CI, hosted storage, worker availability or connector parity before exact evidence.

## Read-only MCP CI bridge
Five candidate tools (50 total): github_ci_status, github_ci_runs, github_ci_run, github_ci_jobs, github_ci_artifacts. Explicit opt-in NANOU_GITHUB_CI_READ_ENABLED=true. Fixed public GitHub repository and two approved MCP branches, GET only, no credentials, redirects, proxy environment, arbitrary URLs, raw logs or artifact downloads. Jobs provide canonical GitHub log links. Public unauthenticated rate limits apply; bounded output and one concurrent request. Unit tests use synthetic MockTransport; live opt-in smoke and connector rescan are separate. Write/dispatch, webhooks, releases, package publication and OIDC remain disabled/unimplemented. 
