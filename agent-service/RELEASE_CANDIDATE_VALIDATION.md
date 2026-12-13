# Release candidate validation: isolated execution and integrated missions

The standard GitHub-hosted Linux workflow builds the public candidate image
without publishing it. A new fixed synthetic execution probe runs inside the
non-root image with no host mounts, no network, no added credentials, no
published ports, no capabilities, no-new-privileges, default seccomp, a
read-only root, bounded tmpfs, CPU, RAM, PID and wall-time limits.
The probe executes one trusted Python unittest fixture in disposable scratch
space and checks the effective restrictions. It is not an arbitrary-code API,
not a public execution worker, and not evidence of a tenant isolation boundary
suitable for hostile programs. Do not connect it to user requests or pass
customer source, secrets or GitHub credentials to the runner.

The real Chromium CI gate also composes the project-neutral mission executor,
authorized virtual workspace, native DOCX engine and browser tools in one
MCP request; it checks step results, file digest, native document roundtrip,
tenant denial, metering and idempotent replay with synthetic identities.
It is a local integration test, not a deployed public MCP.

Release gates still require independent security review, a separately
authorized non-root runtime with enforced network/process isolation, dedicated
public OAuth and database provisioning, actual sandbox merchant readback
and reconciliation, a reviewed production quote/renewal policy, privacy/terms
and publication approval. No owner Render configuration or production
payment service is changed. Record exact CI results rather than infer success
from source changes.
