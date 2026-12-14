# Private candidate delivery runbook

Verify repo, branch, exact HEAD and git status. Never edit Android for MCP tasks. Each patch requires targeted tests, diff review, non-force push and exact-commit CI.

1. Storage: bind managed runtime role through approved secret manager; dedicated DSN sslmode=verify-full, separate random 32-byte AES key. Never expose credentials or reuse Papi. Verify TLS and restricted role, save/reopen synthetic file, restart, encrypted backup and isolated restore.
2. Worker: authorized separate Linux Docker host only; pinned image, reviewed digest allowlist, dedicated credential, loopback gateway behind restricted TLS proxy. No browser Docker socket, hostile-code promise or user tasks in CI. Test auth/source denial, timeout, output and cleanup.
3. Reconnect: distinguish Render OOM/cold-start from OAuth expiry. Test low-memory profile. Owner logs into exact Auth0 tenant; verify rotating refresh and client grants without broader scopes or disabled expiry. Never read tokens.
4. Release: exact SHA and CI 5/5; approved isolated private target and free quota; configure through secure channel, deploy, authenticated tools/list and E2E, rollback on failure. Stable service unchanged; no public release, merge or live payment without authorization.
5. Backlog: implement genuine bounded binary, coding/build, document/media and checkpoint capabilities, not artificial tool count.

6. GitHub dev: preserve branch feat/github-dev-execution and all existing QA gates. Verify portable jobs and review CodeQL SARIF; do not infer a code failure from cancelled macOS job with no logs. CI metadata bridge is disabled by default; opt in only on authorized isolated preview. Use fixed read-only public repo metadata and canonical log links; no user commands, secrets, dispatch, artifact download, release or package publication. Validate unit tests and authenticated MCP tool discovery before activation.

7. Owner-local dispatch only: validate exact reviewed SHA and matching workflow blob on default branch; keep Android unchanged without separate authorization. No automatic retry on ambiguous POST. Webhook is separate opt-in service, bounded HMAC-verified completion hints only; durable replay store, TLS/rate limits and live delivery are rollout gates. CI worker archive is not a signed release or a hosted execution service.

8. Manual dispatch registration: only the identical manual-only workflow file may be added to android-alternative, with no change to Android code, workflow settings or branch designation. The registration-only commit uses [skip ci] to avoid unrelated APK builds; never use this marker on the MCP candidate. Validate exact reviewed candidate with all normal CI and verify actual manual dispatch against the MCP ref. The reusable definition is pinned to f99f458; update and review its pin explicitly for future pipeline changes.

9. Manual dispatch now uses a dedicated Linux-only fixed test job with its own concurrency group; retain the full automatic portable matrix and private QA gates. No cancellation of automatic runs by manual dispatch. Verify same workflow blob on candidate/default and actual reviewed-SHA dispatch result. Do not overwrite nonempty hosted QA snapshots; matching ciphertext alone does not prove successful decryption or direct TLS.

10. Session continuity: distinguish live-context resume from durable profiles and OAuth refresh. Test exact singleton reattach, ambiguity refusal, expiry and UI. Use a bounded idle TTL on isolated preview only, retain all memory gates, no artificial keepalive or credential storage in UI. Verify actual host OAuth client grant and real refresh; do not enable static-key alternative for ChatGPT without host support.
