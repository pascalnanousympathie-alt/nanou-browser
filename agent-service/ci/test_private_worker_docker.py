"""Actual dedicated Docker worker, synthetic trusted CI fixtures only."""
import os
from pathlib import Path

from private_worker import execute, MAX_OUTPUT


def test_real_isolated_python_worker():
    image = os.environ["NANOU_TEST_WORKER_IMAGE"]
    fixture = (Path(__file__).parent / "isolated_execution_fixture.py").read_bytes()
    result = execute(image, fixture, 20)
    assert result["status"] == "completed", result
    assert result["cleanup_verified"]
    assert "Trusted isolated Linux fixture PASS" in result["output"]
    simple = execute(image, b"print(sum([2, 3, 5]))", 10)
    assert simple == {"status":"completed", "output":"10\n", "exit_code":0, "cleanup_verified":True}
    failed = execute(image, b"raise ValueError('synthetic failure')", 10)
    assert failed["status"] == "failed" and failed["exit_code"] != 0 and failed["cleanup_verified"]
    flooded = execute(image, b"print('x' * 100000)", 10)
    assert flooded["status"] == "output_limit" and len(flooded["output"]) <= MAX_OUTPUT and flooded["cleanup_verified"]
    expired = execute(image, b"import time; time.sleep(60)", 3)
    assert expired["status"] == "timeout" and expired["cleanup_verified"]
