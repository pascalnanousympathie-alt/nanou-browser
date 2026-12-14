"""Trusted synthetic execution probe; no customer code or service credentials."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

assert sys.platform == "linux" and os.geteuid() != 0
status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
assert int(status["CapEff"].strip(), 16) == 0
assert status["NoNewPrivs"].strip() == "1"
assert status["Seccomp"].strip() == "2"
assert not Path("/var/run/docker.sock").exists()
assert not any(name.startswith(("NANOU_", "GITHUB_", "AWS_", "AZURE_")) for name in os.environ)
assert set(os.listdir("/sys/class/net")) == {"lo"}
try:
    socket.create_connection(("192.0.2.1", 443), timeout=1)
except OSError:
    pass
else:
    raise AssertionError("Network unexpectedly reachable")
# Read-only mount is checked independently of normal UNIX ownership.
mounts = [line.split() for line in Path("/proc/mounts").read_text().splitlines()]
root = next(row for row in mounts if row[1] == "/")
assert "ro" in root[3].split(",")
tmp = next(row for row in mounts if row[1] == "/tmp")
assert {"noexec", "nosuid", "nodev"} <= set(tmp[3].split(","))
for name, ceiling in (("memory.max", 128 * 1024 * 1024), ("pids.max", 32)):
    value = Path("/sys/fs/cgroup", name).read_text().strip()
    assert value != "max" and 0 < int(value) <= ceiling
quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
assert quota != "max" and 0 < int(quota) / int(period) <= 0.5
with tempfile.TemporaryDirectory(dir="/tmp") as directory:
    work = Path(directory)
    (work / "solution.py").write_text("def total(values):\n    return sum(values)\n")
    (work / "test_solution.py").write_text(
        "import unittest\nfrom solution import total\n"
        "class TestSolution(unittest.TestCase):\n"
        "    def test_total(self):\n        self.assertEqual(total([1, 2, 3]), 6)\n"
    )
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(work)],
                   cwd=work, check=True, timeout=10)
assert not work.exists()
print("Trusted isolated Linux fixture PASS: process, filesystem, egress and resource limits")
