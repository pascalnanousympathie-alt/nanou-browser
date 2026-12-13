from private_worker_bridge import worker_status


def test_disabled(monkeypatch):
    monkeypatch.delenv("NANOU_PRIVATE_WORKER_ENABLED", raising=False)
    assert worker_status() == {"status": "disabled", "execution_available": False}


def test_invalid(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENABLED", "true")
    for url in ("", "http://example.org/v1/execute", "https://example.org/v1/execute?x=1", "https://example.org:abc/v1/execute"):
        monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENDPOINT", url)
        assert worker_status()["status"] == "configuration_invalid"


def test_no_execution_before_review(monkeypatch):
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENDPOINT", "https://example.org/v1/execute")
    assert worker_status() == {"status": "security_review_required", "execution_available": False}
