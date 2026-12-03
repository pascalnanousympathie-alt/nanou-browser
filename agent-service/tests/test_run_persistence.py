from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

import server
from server import RunRecord, RunRegistry
from run_store import persisted_run_values


class FakeRunStore:
    def __init__(self):
        self.rows = {}
        self.saved_statuses = []
        self.opened = False
        self.closed = False
        self.recovered = 0
        self.pruned = 0
        self.fail_save = False

    async def open(self):
        self.opened = True

    async def close(self):
        self.closed = True

    async def save(self, record):
        if self.fail_save:
            raise OSError("synthetic storage failure")
        self.saved_statuses.append(record.status)
        self.rows[record.run_id] = persisted_run_values(record)

    async def get(self, run_id):
        return self.rows.get(run_id)

    async def recover_after_restart(self):
        recovered = 0
        for row in self.rows.values():
            if row["status"] in ("queued", "running"):
                row["status"] = "interrupted"
                row["error"] = "Service restarted; retry manually."
                row["finished_at"] = datetime.now(timezone.utc)
                recovered += 1
            row["session_id"] = None
            if isinstance(row.get("result"), dict):
                row["result"].pop("session_id", None)
        self.recovered = recovered
        return recovered

    async def prune(self):
        self.pruned += 1
        return 0


def test_run_registry_persists_queued_running_and_completed(monkeypatch):
    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")

    async def allow_public_url(url):
        return url

    async def complete_run(*_args):
        return {
            "status": "completed",
            "session_id": "ephemeral-session",
            "answer": "synthetic persisted answer",
            "url": "https://example.com",
            "title": "Example Domain",
            "steps": 1,
            "trace": [],
        }

    monkeypatch.setattr(server, "_assert_public_url", allow_public_url)
    monkeypatch.setattr(server, "_run_autonomous", complete_run)
    registry = RunRegistry()
    store = FakeRunStore()
    registry.store = store

    async def exercise():
        record = await registry.start("find public contact details", "https://example.com", None, 3)
        await record.task
        assert record.status == "completed"
        assert store.rows[record.run_id]["status"] == "completed"
        assert store.rows[record.run_id]["result"]["answer"] == "synthetic persisted answer"
        assert store.saved_statuses[0] == "queued"
        assert "running" in store.saved_statuses
        assert store.saved_statuses[-1] == "completed"

    asyncio.run(exercise())


def test_restart_recovers_inflight_runs_without_replaying(monkeypatch):
    registry_before_restart = RunRegistry()
    store = FakeRunStore()
    unfinished = RunRecord(
        run_id="2f7e50e1-4cb8-4f64-aea7-69e09edaf9b7",
        goal="inspect a public page",
        start_url="https://example.com",
        session_id="process-bound-session",
        max_steps=4,
        status="running",
        created_at=100.0,
        started_at=101.0,
    )
    completed = RunRecord(
        run_id="c0d17bb0-2e2f-42c5-9500-05cfbbf7d0f4",
        goal="read a public title",
        start_url="https://example.org",
        session_id="completed-session",
        max_steps=2,
        status="completed",
        created_at=90.0,
        finished_at=95.0,
        result={"answer": "already completed", "session_id": "completed-session"},
    )

    async def seed():
        await store.save(unfinished)
        await store.save(completed)

    asyncio.run(seed())
    registry_after_restart = RunRegistry()
    registry_after_restart.store = store

    async def exercise():
        await registry_after_restart.startup()
        recovered = await registry_after_restart.get(unfinished.run_id)
        old_completed = await registry_after_restart.get(completed.run_id)
        assert store.opened is True
        assert store.recovered == 1
        assert store.pruned == 1
        assert recovered.status == "interrupted"
        assert recovered.session_id is None
        assert "restarted" in recovered.error.lower()
        assert old_completed.status == "completed"
        assert old_completed.session_id is None
        assert "session_id" not in old_completed.result
        await registry_after_restart.shutdown()
        assert store.closed is True

    asyncio.run(exercise())


def test_run_status_can_be_loaded_after_memory_registry_is_lost():
    store = FakeRunStore()
    original = RunRecord(
        run_id="8d36d5b0-42fd-40c0-ae9e-bbc7b54e8b90",
        goal="summarize a public page",
        start_url="https://example.com",
        session_id=None,
        max_steps=5,
        status="completed",
        created_at=200.0,
        finished_at=205.0,
        result={"answer": "persisted"},
    )
    asyncio.run(store.save(original))
    restored_registry = RunRegistry()
    restored_registry.store = store

    restored = asyncio.run(restored_registry.get(original.run_id))
    assert restored is not None
    assert restored.status == "completed"
    assert restored.result["answer"] == "persisted"
    assert "trace" not in restored.result
    assert "session_id" not in restored.result


def test_cancelled_run_state_is_persisted(monkeypatch):
    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")

    async def allow_public_url(url):
        return url

    gate = asyncio.Event()

    async def wait_for_cancel(*_args):
        await gate.wait()
        return {"answer": "should not complete"}

    monkeypatch.setattr(server, "_assert_public_url", allow_public_url)
    monkeypatch.setattr(server, "_run_autonomous", wait_for_cancel)
    registry = RunRegistry()
    store = FakeRunStore()
    registry.store = store

    async def exercise():
        record = await registry.start("wait for a public page", "https://example.com", None, 2)
        await asyncio.sleep(0)
        assert record.status == "running"
        assert await registry.cancel(record.run_id) is True
        await asyncio.gather(record.task, return_exceptions=True)
        assert record.status == "cancelled"
        assert store.rows[record.run_id]["status"] == "cancelled"

    asyncio.run(exercise())


def test_storage_failure_prevents_browser_task_from_starting(monkeypatch):
    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")

    async def allow_public_url(url):
        return url

    browser_started = False

    async def should_not_run(*_args):
        nonlocal browser_started
        browser_started = True
        return {}

    monkeypatch.setattr(server, "_assert_public_url", allow_public_url)
    monkeypatch.setattr(server, "_run_autonomous", should_not_run)
    registry = RunRegistry()
    store = FakeRunStore()
    store.fail_save = True
    registry.store = store

    async def exercise():
        with pytest.raises(RuntimeError, match="task was not started"):
            await registry.start("read a public title", "https://example.com", None, 2)
        await asyncio.sleep(0)
        assert registry.records == {}
        assert browser_started is False

    asyncio.run(exercise())


@pytest.mark.parametrize("goal", ["", "  ", "x", "x" * 4001])
def test_run_goal_is_validated_before_persistence(monkeypatch, goal):
    monkeypatch.setenv("NANOU_LLM_API_KEY", "test-only-model-key")
    registry = RunRegistry()
    store = FakeRunStore()
    registry.store = store

    async def exercise():
        with pytest.raises(ValueError, match="Goal must contain"):
            await registry.start(goal, "https://example.com", None, 2)
        assert store.rows == {}

    asyncio.run(exercise())



def test_persisted_run_values_redact_secrets_and_drop_page_trace():
    record = RunRecord(
        run_id="d1d64b65-f91d-4a20-93e2-67b3b68c3d4a",
        goal="Read page with API_KEY=sk-proj-ABCDEFGHIJKLMNOPQRSTUV and password=hunter2",
        start_url="https://example.com/private?access_token=super-secret#fragment",
        session_id="ephemeral-session-id",
        max_steps=4,
        status="completed",
        result={
            "status": "completed",
            "session_id": "ephemeral-session-id",
            "answer": "Authorization: Bearer abcdefghijklmnop password=letmein",
            "url": "https://example.com/private?token=secret-value",
            "title": "Public title",
            "steps": 2,
            "trace": [{"observation": "page body with private content"}],
        },
        error="seed phrase: alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu",
    )

    values = persisted_run_values(record)
    serialized = repr(values)

    assert "sk-proj-ABCDEFGHIJKLMNOPQRSTUV" not in serialized
    assert "hunter2" not in serialized
    assert "abcdefghijklmnop" not in serialized
    assert "letmein" not in serialized
    assert "secret-value" not in serialized
    assert "alpha beta gamma" not in serialized
    assert values["session_id"] is None
    assert "?" not in values["start_url"]
    assert "trace" not in values["result"]
    assert "session_id" not in values["result"]
    assert values["result"]["answer"].find("[REDACTED]") >= 0
