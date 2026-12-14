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


def test_reviewed_gateway_uses_real_isolated_worker():
    import json
    from hashlib import sha256
    from private_worker_gateway import Settings, dispatch
    source = "print(sum([4, 6]))"
    synthetic_token = "z" * 43
    settings = Settings(synthetic_token, os.environ["NANOU_TEST_WORKER_IMAGE"],
                        frozenset({sha256(source.encode()).hexdigest()}))
    raw = json.dumps({"source": source, "timeout_seconds": 10}).encode()
    assert dispatch(settings, "Bearer wrong", raw)[0] == 401
    denied = json.dumps({"source": "print(99)", "timeout_seconds": 10}).encode()
    assert dispatch(settings, "Bearer "+synthetic_token, denied)[0] == 403
    status, result = dispatch(settings, "Bearer "+synthetic_token, raw)
    assert status == 200
    assert result == {"status": "completed", "output": "10\n", "exit_code": 0, "cleanup_verified": True}
