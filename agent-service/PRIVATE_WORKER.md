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
