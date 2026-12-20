#!/bin/bash
set -eu
dir=$(mktemp -d)
"${CHROME:?}" --headless --disable-dev-shm-usage --remote-debugging-port=0 --user-data-dir="$dir" about:blank >/dev/null 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for i in $(seq 1 100); do if test -s "$dir/DevToolsActivePort"; then break; fi; sleep .1; done
export NANOU_BROWSER_CDP_URL="http://127.0.0.1:$(head -1 "$dir/DevToolsActivePort")"
export NANOU_QA_HTTPS="${NANOU_QA_HTTPS:-https://example.org/}"
"${PYTHON:-python}" tests/agent.py
