# Private isolated execution worker (candidate)

Separate operator-only Linux Docker runner, not an MCP tool or web service.
No browser service, payment DB, OAuth secret or live plugin is changed.

Build the exact dedicated image locally on an explicitly authorized,
disposable dedicated Linux Docker worker host:

    docker build -f Dockerfile.private-worker -t nanou-private-worker:local .
    image_id="$(docker image inspect --format '{{.Id}}' nanou-private-worker:local)"
    python agent-service/private_worker.py --image-id "$image_id" --timeout 10 < reviewed-demo.py

The operator reviews the bounded input file before submission. The runner
takes only UTF-8 Python source (16 KiB) via stdin. It accepts an exact
local image ID, not a mutable tag, shell, arbitrary command, package,
mount, container name, environment, URL or remote Docker host. The
container is disposable and non-root, with no network, host mounts,
Docker socket, forwarded environment or published ports. Read-only root,
no capabilities, no-new-privileges, default seccomp, bounded tmpfs,
RAM, CPU, PIDs, wall time and output. All exit paths use explicit removal of the runner's unique generated
container name, followed by a successful exact-name daemon listing proving
absence. Do not combine automatic removal and forced removal: CI exposed
a cleanup race during output overflow. Cleanup failure is not success.

The fixed synthetic isolation fixture comes from the previously validated
development branch. Actual CI runs it through the new runner, then verifies
execution, exception, output bound, timeout and cleanup. These checks do
not establish isolation against arbitrary hostile code or a production SLA.

Do NOT put the Docker daemon or socket on the Browser/API process,
deploy an unauthenticated code execution endpoint, or send customer
source, credentials or general tasks to GitHub-hosted CI. CI here runs
checked-in trusted synthetic tests only. Render Free is not an established
Docker execution host; a dedicated authorized execution machine with
appropriate stronger sandboxing, network/storage policy, authentication,
request admission, auditing and security review remains necessary before
connecting this runner to MCP. No new paid services are authorized.


## Reviewed-source gateway and MCP tool (development candidate)

The owner MCP tool `worker_execute_reviewed_python` sends bounded UTF-8 source
to a single operator-configured HTTPS endpoint, with certificate verification,
no redirects or ambient proxy, a dedicated revocable bearer credential and
one in-flight request per browser process. Both sides remain disabled by
default. `worker_execution_status` reports configuration, not host availability.

On a separate explicitly authorized Linux Docker execution host, the
`private_worker_gateway.py` process binds to 127.0.0.1:8767. It accepts only
POST /v1/execute with exact request framing, its dedicated credential, a
1-20 second timeout, and an exact SHA-256 source digest pre-approved by the
operator. It then delegates to the existing pinned-image, non-root,
network-disabled, resource-bounded Docker runner. Configure an operator
managed TLS reverse proxy with request size/rate limits and restricted
network access; do not publish the loopback service or the Docker daemon.
Keep browser, payment, database and OAuth secrets off this host.

Gateway configuration (names only): NANOU_PRIVATE_WORKER_GATEWAY_ENABLED,
NANOU_PRIVATE_WORKER_AUTH_TOKEN, NANOU_PRIVATE_WORKER_IMAGE_ID,
NANOU_PRIVATE_WORKER_REVIEWED_SHA256 (comma-separated lowercase SHA-256
digests of reviewed sources). Browser configuration:
NANOU_PRIVATE_WORKER_ENABLED, NANOU_PRIVATE_WORKER_ENDPOINT,
NANOU_PRIVATE_WORKER_AUTH_TOKEN. Use a separate random credential in the
approved secret manager; never reuse owner/OAuth credentials.

This is a reviewed-code execution candidate, not unrestricted or hostile-code
sandboxing. A dedicated host, TLS and network validation, revocation, independent
security review and actual deployed MCP end-to-end test remain rollout gates.
GitHub Actions runs fixed checked-in synthetic code only, never customer tasks.

## Explicit gateway reachability check

The existing `worker_execution_status` MCP tool has an optional
`probe: true` argument. Without it, status remains a local configuration
check and performs no network request. The opt-in probe uses authenticated
GET /v1/status on the fixed, operator-configured HTTPS origin, with certificate
validation, no redirects or ambient proxies, bounded response and timeouts,
and no submitted source. The gateway returns a fixed protocol marker only
after authentication, rejects ambiguous headers and request bodies, and
never invokes the Docker runner. A gateway-authenticated result does not
certify Docker availability, isolation, or reviewed-code execution; those
remain separate real-host acceptance gates. No automatic polling or retry
is introduced.
