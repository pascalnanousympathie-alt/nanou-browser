"""Durable bounded static-check jobs, NOT a shell or arbitrary code runner.

Only explicitly approved synthetic workspace revisions are inspected.
No imports of workspace code, eval/exec, subprocess, host paths, network,
external side effects or LLM decisions occur. One read-only step and its
checkpoint/metering commit in the same ledger transaction.
"""
from __future__ import annotations

import asyncio
import ast
from datetime import datetime, timezone
import json
import logging
from pathlib import PurePosixPath
import time
import warnings
from uuid import uuid4

from commercial_store import _time
from public_runtime import PRINCIPAL
from public_workspace import SandboxWorkspace, TEXT, validate_path, text_content
from tenant_policy import TenantContext, _resource

MAX_STEPS = 8
MAX_SOURCE = 16 * 1024
MAX_JOBS = 24
GLOBAL_JOBS = 256
JOB_TTL = 180
RETENTION = 7 * 86400
ACTIVE = ("planned", "queued", "paused")
TERMINAL = ("completed", "failed", "cancelled", "expired", "blocked")
TOOLS = frozenset({"agent_plan", "agent_resume", "agent_pause", "agent_cancel",
                   "agent_progress", "agent_history", "agent_checkpoint", "artifact_export"})
SCHEMA = """
CREATE TABLE IF NOT EXISTS sandbox_static_jobs (
    owner_id TEXT NOT NULL REFERENCES accounts(account_id),
    job_id TEXT NOT NULL,
    grant_generation TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('planned','queued','paused','completed','failed','cancelled','expired','blocked')),
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    deadline BIGINT NOT NULL,
    steps TEXT NOT NULL CHECK(length(steps)<=8192),
    checkpoint TEXT NOT NULL CHECK(length(checkpoint)<=8192),
    next_step INTEGER NOT NULL CHECK(next_step BETWEEN 0 AND 8),
    reason TEXT NOT NULL,
    PRIMARY KEY(owner_id,job_id)
)
"""
SELECT = """SELECT job_id,grant_generation,status,created_at,updated_at,deadline,
                   steps,checkpoint,next_step,reason FROM sandbox_static_jobs"""


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


def _reject_constant(_):
    raise ValueError("Non-finite JSON value.")


def _unique_pairs(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("Duplicate JSON key.")
        result[k] = v
    return result


def _check(kind, source):
    """Return only bounded diagnostics, never echo source or raw exceptions."""
    try:
        if kind == "python_syntax":
            # AST parsing only, not execution, import or a runtime test.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                ast.parse(source, filename="<synthetic-workspace>", mode="exec")
        elif kind == "json_validate":
            json.loads(source, parse_constant=_reject_constant, object_pairs_hook=_unique_pairs)
        elif kind != "text_summary":
            raise ValueError("Unsupported check.")
        return {"check": kind, "ok": True, "characters": len(source),
                "lines": len(source.splitlines())}
    except (SyntaxError, json.JSONDecodeError) as exc:
        return {"check": kind, "ok": False, "code": "invalid_syntax",
                "line": max(0, int(exc.lineno or 0)),
                "column": max(0, int(getattr(exc, "colno", None) or getattr(exc, "offset", None) or 0))}
    except (ValueError, TypeError, RecursionError, OverflowError):
        return {"check": kind, "ok": False, "code": "invalid_or_too_complex"}


def _kind(path):
    suffix = PurePosixPath(path).suffix.lower()
    return {".py": "python_syntax", ".json": "json_validate"}.get(suffix, "text_summary")


class StaticJobManager:
    def __init__(self, workspace):
        if not isinstance(workspace, SandboxWorkspace):
            raise TypeError("Explicit dedicated synthetic workspace required.")
        self.workspace = workspace
        self.ledger = workspace.ledger
        with self.ledger._transaction() as db:
            db.execute(SCHEMA)

    @staticmethod
    def _record(row):
        return {"job_id": row[0], "status": row[2], "created_at": row[3],
                "updated_at": row[4], "deadline": row[5], "total_steps": len(json.loads(row[6])),
                "completed_steps": row[8], "reason": row[9],
                "execution": "static_checks_only"}

    def _row(self, db, owner, job_id):
        row = db.execute(SELECT + " WHERE owner_id=? AND job_id=?",
                         (owner, _resource(job_id))).fetchone()
        if row is None:
            raise ValueError("Job unavailable.")
        return row

    def _update(self, db, owner, job_id, status, reason, *, results=None, next_step=None):
        if results is None:
            db.execute("""UPDATE sandbox_static_jobs SET status=?,reason=?,updated_at=?
                          WHERE owner_id=? AND job_id=?""",
                       (status, reason, int(time.time()), owner, job_id))
        else:
            db.execute("""UPDATE sandbox_static_jobs
                          SET status=?,reason=?,updated_at=?,checkpoint=?,next_step=?
                          WHERE owner_id=? AND job_id=?""",
                       (status, reason, int(time.time()), _json(results), next_step, owner, job_id))
        return self._row(db, owner, job_id)

    def _grant(self, db, owner, generation):
        return (self.workspace._grant_active(db, owner)
                and generation == self.workspace._grant_generation(db, owner))

    def _expire(self, db, now):
        db.execute("""UPDATE sandbox_static_jobs SET status='expired',reason='deadline',updated_at=?
                      WHERE status IN ('planned','queued','paused') AND deadline<=?""", (now, now))
        # Only old terminal records in this dedicated synthetic job table.
        db.execute("""DELETE FROM sandbox_static_jobs
                      WHERE status NOT IN ('planned','queued','paused') AND updated_at<?""",
                   (now - RETENTION,))

    def _plan(self, db, owner, files, request_id):
        request_id = _resource(request_id)
        if not isinstance(files, list) or not 1 <= len(files) <= MAX_STEPS:
            raise ValueError("Choose one to eight file revisions.")
        seen = set()
        steps = []
        for item in files:
            if not isinstance(item, dict) or set(item) != {"path", "revision"}:
                raise ValueError("Use exact path and revision pairs.")
            path = item["path"]
            if validate_path(path) not in TEXT or path in seen:
                raise ValueError("Choose distinct text files.")
            seen.add(path)
            revision = _resource(item["revision"])
            steps.append({"path": path, "revision": revision, "check": _kind(path)})
        now = int(time.time())
        self._expire(db, now)
        expiry = self.workspace._grant_active(db, owner)
        generation = self.workspace._grant_generation(db, owner)
        if not expiry or not generation:
            raise ValueError("Fresh human workspace authorization required.")
        # Caller-supplied random request ID enables idempotent creation.
        # It never selects an account; identical UUIDs across tenants are valid.
        existing = db.execute(SELECT + " WHERE owner_id=? AND job_id=?", (owner, request_id)).fetchone()
        if existing is not None:
            if existing[1] != generation or json.loads(existing[6]) != steps:
                raise ValueError("Job request ID already used.")
            return self._record(existing)
        if db.execute("SELECT count(*) FROM sandbox_static_jobs WHERE owner_id=?", (owner,)).fetchone()[0] >= MAX_JOBS:
            raise ValueError("Job history limit reached.")
        if db.execute("SELECT count(*) FROM sandbox_static_jobs").fetchone()[0] >= GLOBAL_JOBS:
            raise ValueError("Sandbox job capacity reached.")
        if db.execute("""SELECT count(*) FROM sandbox_static_jobs WHERE owner_id=?
                         AND status IN ('planned','queued','paused')""", (owner,)).fetchone()[0]:
            raise ValueError("Finish or cancel your existing job first.")
        for step in steps:
            row = self.workspace._file(db, owner, step["path"])
            self.workspace._require_revision(row, step["revision"])
            if row[3] > MAX_SOURCE:
                raise ValueError("Static checks support up to 16 KiB per file.")
            text_content(bytes(row[4]))
        self.ledger._ensure_account(db, owner)
        db.execute("""INSERT INTO sandbox_static_jobs
                      (owner_id,job_id,grant_generation,status,created_at,updated_at,deadline,steps,checkpoint,next_step,reason)
                      VALUES (?,?,?,'planned',?,?,?,?,?,0,'')""",
                   (owner, request_id, generation, now, now, min(expiry, now + JOB_TTL), _json(steps), "[]"))
        return self._record(self._row(db, owner, request_id))

    def _export(self, db, owner, row, path):
        if row[2] not in ("completed", "failed") or not self._grant(db, owner, row[1]):
            raise ValueError("Completed report and original human grant required.")
        suffix = validate_path(path)
        report = {**self._record(row), "results": json.loads(row[7])}
        if suffix == ".json":
            data = (json.dumps(report, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
        elif suffix == ".md":
            lines = [
                "# Nanou static-check report", "",
                f"Job: {row[0]}", f"Status: {row[2]}", "",
                "Static analysis only. No workspace code was executed.",
                "Python checks parse the AST; they do not validate runtime behavior.",
                "JSON checks parse documents; other supported text is summarized.",
                "", "| Step | File | Check | Result | Diagnostic |",
                "|---:|---|---|---|---|",
            ]
            for result in report["results"]:
                diagnostic = result.get("code", "-")
                if "line" in result:
                    diagnostic += f" (line {result['line']}, column {result['column']})"
                lines.append(f"| {result['step']} | {result['path']} | {result['check']} | "
                             f"{'OK' if result['ok'] else 'FAIL'} | {diagnostic} |")
            data = ("\n".join(lines) + "\n").encode("utf-8")
        else:
            raise ValueError("Report export supports .json and .md only.")
        stamp, month = _time(datetime.now(timezone.utc))
        if not self.ledger._consume_in_transaction(db, owner, stamp, month)["allowed"]:
            return {"error": "Monthly quota exhausted."}
        return self.workspace._create(db, owner, path, data)

    def invoke(self, name, args):
        ctx = PRINCIPAL.get()
        if not isinstance(ctx, TenantContext) or name not in TOOLS:
            return {"error": "Job operation unavailable."}
        fields = {"agent_plan": {"files", "request_id"}, "agent_history": set(),
                  "artifact_export": {"job_id", "path"}}
        if not isinstance(args, dict) or set(args) != fields.get(name, {"job_id"}):
            return {"error": "Invalid job arguments."}
        owner = ctx.account
        try:
            with self.ledger._transaction() as db:
                self._expire(db, int(time.time()))
                if name == "agent_plan":
                    return self._plan(db, owner, args["files"], args["request_id"])
                if name == "agent_history":
                    rows = db.execute(SELECT + " WHERE owner_id=? ORDER BY created_at DESC,job_id LIMIT ?",
                                      (owner, MAX_JOBS)).fetchall()
                    return {"jobs": [self._record(r) for r in rows]}
                row = self._row(db, owner, args["job_id"])
                jid, generation, status = row[:3]
                if name == "artifact_export":
                    return self._export(db, owner, row, args["path"])
                if name == "agent_progress":
                    return self._record(row)
                if name == "agent_checkpoint":
                    if not self._grant(db, owner, generation):
                        raise ValueError("Original human workspace authorization required.")
                    # Metadata + bounded diagnostics, not source.
                    return {**self._record(row), "results": json.loads(row[7])}
                if status in TERMINAL:
                    return self._record(row)
                if name == "agent_cancel":
                    return self._record(self._update(db, owner, jid, "cancelled", "user_cancel"))
                if name == "agent_pause":
                    return self._record(self._update(db, owner, jid, "paused", "user_pause"))
                if name == "agent_resume":
                    if not self._grant(db, owner, generation):
                        return self._record(self._update(db, owner, jid, "blocked", "grant_changed"))
                    if status == "queued":
                        return self._record(row)
                    return self._record(self._update(db, owner, jid, "queued", ""))
                raise ValueError("Unsupported job action.")
        except (ValueError, TypeError, UnicodeError):
            return {"error": "Job rejected. Check authorization, file revision, state or capacity."}
        except Exception:
            return {"error": "Job storage unavailable."}

    def tick(self):
        """Trusted scheduler only. Atomic step; no external execution to replay."""
        if PRINCIPAL.get() is not None:
            raise ValueError("Internal scheduler required.")
        with self.ledger._transaction() as db:
            now = int(time.time())
            self._expire(db, now)
            selected = db.execute("""SELECT owner_id,job_id FROM sandbox_static_jobs
                                     WHERE status='queued' ORDER BY updated_at,created_at,job_id LIMIT 1""").fetchone()
            if selected is None:
                return False
            owner, jid = selected
            row = self._row(db, owner, jid)
            if not self._grant(db, owner, row[1]):
                self._update(db, owner, jid, "blocked", "grant_changed")
                return True
            steps, results, index = json.loads(row[6]), json.loads(row[7]), row[8]
            step = steps[index]
            try:
                file = self.workspace._file(db, owner, step["path"])
                self.workspace._require_revision(file, step["revision"])
                if file[3] > MAX_SOURCE:
                    raise ValueError("File too large.")
                source = text_content(bytes(file[4]))
            except (ValueError, UnicodeError):
                self._update(db, owner, jid, "blocked", "file_changed")
                return True
            stamp, month = _time(datetime.now(timezone.utc))
            if not self.ledger._consume_in_transaction(db, owner, stamp, month)["allowed"]:
                self._update(db, owner, jid, "blocked", "quota_exhausted")
                return True
            result = _check(step["check"], source)
            results.append({"step": index + 1, "path": step["path"],
                            "revision": step["revision"], **result})
            index += 1
            if int(time.time()) >= row[5]:
                status, reason = "expired", "deadline"
            elif index == len(steps):
                status = "completed" if all(r["ok"] for r in results) else "failed"
                reason = "" if status == "completed" else "static_check_failed"
            else:
                status, reason = "queued", ""
            self._update(db, owner, jid, status, reason, results=results, next_step=index)
            return True

    async def run(self, stop):
        """Single application-lifetime worker. Multiple ticks serialize in DB.

        Shutdown waits for a bounded in-flight transaction rather than
        cancelling an asyncio.to_thread call while it still runs.
        """
        failures = 0
        while not stop.is_set():
            try:
                await asyncio.to_thread(self.tick)
                failures = 0
            except Exception:
                # No raw source, credential, DSN or exception in logs.
                # Retry only uncommitted transactions, with bounded backoff.
                failures += 1
                if failures >= 3:
                    logging.getLogger(__name__).error("Static scheduler stopped after three transaction failures.")
                    return
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.5 * 2**failures)
            except asyncio.TimeoutError:
                pass
