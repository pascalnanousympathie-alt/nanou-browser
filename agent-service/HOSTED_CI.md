# Free GitHub-hosted development and test gate

Nanou Browser is a public repository. The new development branch workflow
uses only standard GitHub-hosted runners (Ubuntu 24.04 for regression/image, Ubuntu 22.04 for Chromium). No larger runner,
paid provider, cache, artifact upload, external credentials, deployment or
remote desktop service is configured. The previous self-hosted ARM64
workflow remains unchanged.

A push to feat/public-edition-sandbox triggers three independent jobs:

1. Full Python regression with native artifact libraries, a freshly
   initialized private Unix-socket-only PostgreSQL database, a real
   artifact/MCP/PostgreSQL integration test and zero allowed skipped tests.
   JavaScript panel regression follows.
2. Actual non-root, sandbox-enabled Chromium with a synthetic page
   intercepted only after the actual URL and DNS/origin policy accepts it.
   Tests cover manual input, screenshot, profile capture, context isolation
   and restore. This is not full production egress isolation or live login.
   Sandbox startup failures fail the gate; no security bypass is configured.
3. Local owner Docker image build and import-only smoke with container
   networking disabled. No image publication or service deployment.

Read-only permissions, pinned checkout/setup-python versions, non-persistent
checkout credentials, and bounded job timeouts are explicit. Test data and
database contents are synthetic and ephemeral. No cache or artifact storage
is used. No private customer data belongs in the public repository or CI logs.

GitHub Actions is a development/test resource, not a public on-demand
Cloud Computer or a worker for arbitrary customer commands. Hosted CI does
not change production runtime gates or provision commercial hosting.
Verify the actual job result before reporting PASS.


## First hosted run and targeted browser environment correction

Run 49066132342 (commit ae5a4cc): Python/native artifact/PostgreSQL
regression 295 passed, zero failures/errors/skips; JavaScript 1 passed.
The native dependency check passed. Chromium installation succeeded,
but the actual launch failed with "No usable sandbox" on Ubuntu 24.04.
The Chromium diagnostic points to Ubuntu's restricted user namespaces
for developer browser builds. The test never reached browser interaction.
Use the still-available standard Ubuntu 22.04 runner specifically for
the Chromium job, with a read-only environment capability check.
Do not change AppArmor/sysctl settings, disable the browser sandbox,
or run as root. This is a compatibility test environment, not a production
worker selection. Ubuntu 22.04 runner retirement will require a supported
sandbox-compatible replacement. Result evidence from the corrected run
is required before claiming browser success.

First-run image gate also passed: Docker built the image and the
network-disabled import smoke printed "Owner image imports successfully".
No container or image was published.
