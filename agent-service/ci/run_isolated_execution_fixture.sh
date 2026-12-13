#!/usr/bin/env bash
# Trusted CI fixture only. Never accept remote requests or user programs here.
set -euo pipefail
test -n "${GITHUB_RUN_ID:-}"
test -n "${GITHUB_RUN_ATTEMPT:-}"
name="nanou-isolation-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
}
trap cleanup EXIT
# No host mounts, environment forwarding, socket, external network or published ports.
timeout --kill-after=5s 45s docker run --rm -i --name "$name" \
  --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 32 --memory 128m --memory-swap 128m --cpus 0.5 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=8m,mode=1777 \
  --user pwuser --workdir /tmp --entrypoint python nanou-public-ci:local \
  -I -B - < agent-service/ci/isolated_execution_fixture.py
