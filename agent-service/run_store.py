"""PostgreSQL persistence for autonomous browser-run history.

Browser contexts are deliberately not persisted: Playwright sessions are process-bound.
On restart, unfinished runs are marked interrupted and must be explicitly retried.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID
import os
import re

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{8,}")
_TOKEN = re.compile(
    r"\b(?:sk-(?:proj-|live-|test-)?|gh[pousr]_|github_pat_|xox[baprs]-|sb_secret_|AKIA)[A-Za-z0-9_-]{12,}\b"
)
_SECRET_ASSIGNMENT = re.compile(
    r"""(?i)\b(password|passwd|passcode|otp|one[-_ ]time[-_ ]code|api[_-]?key|"""
    r"""access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|private[_-]?key|"""
    r"""authorization)\b\s*[:=]\s*(?:"[^"]*"|'[^']*'|\S+)"""
)
_SEED_PHRASE = re.compile(r"(?i)\b(seed phrase|recovery phrase|mnemonic)\b\s*[:=]\s*[^\r\n]{8,}")


def redact_persisted_text(value: Any, limit: int = 4000) -> str | None:
    if value is None:
        return None
    text = str(value)
    text = _PRIVATE_KEY.sub("[REDACTED PRIVATE KEY]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    text = _TOKEN.sub("[REDACTED TOKEN]", text)
    text = _SECRET_ASSIGNMENT.sub(lambda match: match.group(1) + "=[REDACTED]", text)
    text = _SEED_PHRASE.sub(lambda match: match.group(1) + "=[REDACTED]", text)
    return text[:limit]


def redact_persisted_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return redact_persisted_text(value, 2048)
        host = parts.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = host + (f":{parts.port}" if parts.port else "")
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except ValueError:
        return "[REDACTED URL]"


def persisted_run_values(record: Any) -> dict[str, Any]:
    """Minimize persisted content: no session IDs, page traces, URL queries, or raw secrets."""
    raw_result = record.result if isinstance(record.result, dict) else None
    safe_result = None
    if raw_result is not None:
        safe_result = {
            "status": redact_persisted_text(raw_result.get("status"), 32),
            "reason": redact_persisted_text(raw_result.get("reason"), 80),
            "verification": redact_persisted_text(raw_result.get("verification"), 80),
            "evidence_steps": [n for n in (raw_result.get("evidence_steps") or [])
                               if type(n) is int and 1 <= n <= 20][:20],
            "answer": redact_persisted_text(raw_result.get("answer"), 4000),
            "url": redact_persisted_url(raw_result.get("url")),
            "title": redact_persisted_text(raw_result.get("title"), 300),
            "steps": max(0, min(20, int(raw_result.get("steps", 0) or 0))),
        }
    return {
        "run_id": record.run_id,
        "goal": redact_persisted_text(record.goal, 4000) or "[REDACTED]",
        "start_url": redact_persisted_url(record.start_url),
        "session_id": None,
        "max_steps": record.max_steps,
        "status": record.status,
        "created_at": record.created_at,
        "started_at": record.started_at,
        "finished_at": record.finished_at,
        "result": safe_result,
        "error": redact_persisted_text(record.error, 1000),
    }


def retention_days() -> int:
    try:
        return max(1, min(30, int(os.environ.get("NANOU_RUN_RETENTION_DAYS", "7"))))
    except ValueError:
        return 7


class PostgresRunStore:
    """Small bounded async connection pool for durable run metadata/results."""

    def __init__(self, dsn: str) -> None:
        if not dsn.startswith(("postgres://", "postgresql://")):
            raise ValueError("NANOU_DATABASE_URL must be a PostgreSQL connection URL.")
        self._pool = AsyncConnectionPool(
            conninfo=dsn,
            min_size=0,
            max_size=2,
            max_idle=30,
            kwargs={"row_factory": dict_row},
            open=False,
        )

    async def open(self) -> None:
        await self._pool.open(wait=True, timeout=15)
        try:
            async with self._pool.connection() as connection:
                await connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS nanou_browser_schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )
                    """
                )
                await connection.commit()
                for migration_path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                    version = migration_path.name
                    cursor = await connection.execute(
                        "SELECT 1 FROM nanou_browser_schema_migrations WHERE version = %s",
                        (version,),
                    )
                    if await cursor.fetchone():
                        continue
                    async with connection.transaction():
                        migration = migration_path.read_text(encoding="utf-8")
                        for statement in migration.split(";"):
                            if statement.strip():
                                await connection.execute(statement)
                        await connection.execute(
                            "INSERT INTO nanou_browser_schema_migrations (version) VALUES (%s)",
                            (version,),
                        )
        except Exception:
            await self._pool.close()
            raise

    async def recover_after_restart(self) -> int:
        """Never replay browser actions automatically after a process restart."""
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                UPDATE nanou_browser_agent_runs
                SET
                    status = CASE
                        WHEN status IN ('queued', 'running') THEN 'interrupted'
                        ELSE status
                    END,
                    error = CASE
                        WHEN status IN ('queued', 'running') THEN
                            COALESCE(error, 'Service restarted before completion. Browser sessions are ephemeral; retry the task manually.')
                        ELSE error
                    END,
                    finished_at = CASE
                        WHEN status IN ('queued', 'running') THEN now()
                        ELSE finished_at
                    END,
                    session_id = NULL,
                    result = CASE
                        WHEN result IS NULL THEN NULL
                        ELSE result - 'session_id'
                    END,
                    updated_at = now()
                WHERE session_id IS NOT NULL OR status IN ('queued', 'running')
                """
            )
            await connection.commit()
            return cursor.rowcount

    async def save(self, record: Any) -> None:
        values = persisted_run_values(record)
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO nanou_browser_agent_runs (
                    run_id, goal, start_url, session_id, max_steps, status,
                    created_at, started_at, finished_at, result, error, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    to_timestamp(%s), to_timestamp(%s), to_timestamp(%s), %s, %s, now()
                )
                ON CONFLICT (run_id) DO UPDATE SET
                    goal = EXCLUDED.goal,
                    start_url = EXCLUDED.start_url,
                    session_id = EXCLUDED.session_id,
                    max_steps = EXCLUDED.max_steps,
                    status = EXCLUDED.status,
                    created_at = EXCLUDED.created_at,
                    started_at = EXCLUDED.started_at,
                    finished_at = EXCLUDED.finished_at,
                    result = EXCLUDED.result,
                    error = EXCLUDED.error,
                    updated_at = now()
                """,
                (
                    values["run_id"],
                    values["goal"],
                    values["start_url"],
                    values["session_id"],
                    values["max_steps"],
                    values["status"],
                    values["created_at"],
                    values["started_at"],
                    values["finished_at"],
                    Jsonb(values["result"]) if values["result"] is not None else None,
                    values["error"],
                ),
            )
            await connection.commit()

    async def get(self, run_id: str) -> dict[str, Any] | None:
        try:
            run_id = str(UUID(run_id))
        except (ValueError, TypeError, AttributeError):
            return None
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT run_id::text AS run_id, goal, start_url, session_id, max_steps,
                       status, created_at, started_at, finished_at, result, error
                FROM nanou_browser_agent_runs
                WHERE run_id = %s
                """,
                (run_id,),
            )
            return await cursor.fetchone()

    async def prune(self) -> int:
        days = retention_days()
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                DELETE FROM nanou_browser_agent_runs
                WHERE created_at < now() - (%s * interval '1 day')
                   OR run_id IN (
                       SELECT run_id
                       FROM nanou_browser_agent_runs
                       ORDER BY created_at DESC, run_id DESC
                       OFFSET 500
                   )
                """,
                (days,),
            )
            await connection.commit()
            return cursor.rowcount

    async def close(self) -> None:
        await self._pool.close()
