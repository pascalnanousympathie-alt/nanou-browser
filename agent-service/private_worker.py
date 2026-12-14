"""Operator-only isolated Python runner on a dedicated Linux Docker host.

Not an HTTP/MCP endpoint, not a multi-tenant hostile-code sandbox. No Docker
socket is ever mounted into the child. Do not install alongside the browser
server or credential store. The operator supplies the exact locally built
image ID and reviewed, non-confidential Python source through stdin.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import selectors
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

MAX_SOURCE = 16 * 1024
MAX_OUTPUT = 16 * 1024
MAX_SECONDS = 20
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}\Z")
NAME = re.compile(r"nanou-worker-[0-9a-f]{32}\Z")
DOCKER = ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock")


def command(image, name):
    if not isinstance(image, str) or not IMAGE_ID.fullmatch(image):
        raise ValueError("Exact locally built image ID required.")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Invalid private worker container name.")
    return [*DOCKER, "run", "-i", "--name", name, "--pull", "never",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--pids-limit", "32",
            "--memory", "128m", "--memory-swap", "128m", "--cpus", "0.5",
            "--shm-size", "8m", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=8m,mode=1777",
            "--user", "10001:10001", "--workdir", "/tmp", "--log-driver", "none",
            "--entrypoint", "/usr/local/bin/python", image, "-I", "-B", "-u", "-"]


def _cleanup(name, env):
    # Explicit removal is the only cleanup mechanism. Query the daemon
    # after removal, not just its exit code or human-readable error.
    deadline = time.monotonic() + 8
    for _ in range(3):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            subprocess.run([*DOCKER, "rm", "-f", name], env=env,
                           capture_output=True, timeout=min(3, remaining), check=False)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            listed = subprocess.run(
                [*DOCKER, "ps", "-a", "--filter", "name=^/" + name + "$", "--format", "{{.Names}}"],
                env=env, capture_output=True, timeout=min(3, remaining), check=False)
            if listed.returncode == 0 and listed.stdout.strip() == b"":
                return True
        except (OSError, subprocess.TimeoutExpired):
            pass
        time.sleep(0.1)
    return False


def execute(image, source, timeout=10):
    if not isinstance(source, bytes) or not 1 <= len(source) <= MAX_SOURCE or b"\0" in source:
        raise ValueError("Provide 1-16384 bytes of reviewed UTF-8 Python source.")
    source.decode("utf-8")
    if type(timeout) is not int or not 1 <= timeout <= MAX_SECONDS:
        raise ValueError("Execution timeout must be 1-20 seconds.")
    name = "nanou-worker-" + uuid4().hex
    args = command(image, name)
    if sys.platform != "linux" or not os.path.exists("/var/run/docker.sock"):
        return {"status": "unavailable", "output": "", "exit_code": None,
                "cleanup_verified": True}
    output = bytearray()
    state, exit_code, clean = "failed", None, False
    with tempfile.TemporaryDirectory(prefix="nanou-worker-") as tmp:
        # No ambient tokens, Docker context, registry login or cloud variables.
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "DOCKER_CONFIG": tmp}
        with tempfile.TemporaryFile(mode="w+b", dir=tmp) as stdin:
            stdin.write(source)
            stdin.seek(0)
            proc = None
            try:
                proc = subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, env=env,
                                        start_new_session=True)
                deadline = time.monotonic() + timeout
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            state = "timeout"
                            break
                        if not selector.select(remaining):
                            state = "timeout"
                            break
                        chunk = os.read(proc.stdout.fileno(), 4096)
                        if not chunk:
                            try:
                                exit_code = proc.wait(timeout=max(0.1, deadline-time.monotonic()))
                                state = "completed" if exit_code == 0 else "failed"
                            except subprocess.TimeoutExpired:
                                state = "timeout"
                            break
                        capacity = MAX_OUTPUT - len(output)
                        output.extend(chunk[:capacity])
                        if len(chunk) > capacity:
                            state = "output_limit"
                            break
            except OSError:
                state = "unavailable"
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                    proc.stdout.close()
                    clean = _cleanup(name, env)
                else:
                    clean = True
    if not clean:
        state = "cleanup_unverified"
    return {"status": state, "output": bytes(output).decode("utf-8", errors="replace"),
            "exit_code": exit_code, "cleanup_verified": clean}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--timeout", type=int, default=10)
    args = parser.parse_args()
    try:
        result = execute(args.image_id, sys.stdin.buffer.read(MAX_SOURCE + 1), args.timeout)
    except (ValueError, UnicodeError):
        result = {"status": "rejected", "output": "", "exit_code": None,
                  "cleanup_verified": True}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
