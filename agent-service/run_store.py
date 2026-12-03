"""PostgreSQL persistence for autonomous browser-run history.

Browser contexts are deliberately not persisted: Playwright sessions are process-bound.
On restart, unfinished runs are marked interrupted and must be explicitly retried.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
import os

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


MIGRATIONS_DIR = Path(__file__).parent / "migrations"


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
                    record.run_id,
                    record.goal,
                    record.start_url,
                    record.session_id,
                    record.max_steps,
                    record.status,
                    record.created_at,
                    record.started_at,
                    record.finished_at,
                    Jsonb(record.result) if record.result is not None else None,
                    record.error,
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
