"""PostgreSQL-backed asynchronous render job queue with atomic FOR UPDATE SKIP LOCKED claiming."""

from __future__ import annotations

import uuid
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .postgres_catalog import DEFAULT_POSTGRES_URL

VALID_JOB_TYPES = frozenset({"preview", "render_scene", "render_episode", "mux_master"})


class PostgresRenderJobRepository:
    def __init__(self, dsn: str = DEFAULT_POSTGRES_URL) -> None:
        self._dsn = dsn
        self._initialized = False

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        conn = psycopg.connect(self._dsn, row_factory=dict_row, connect_timeout=5)
        if not self._initialized:
            self._ensure_schema(conn)
            self._initialized = True
        return conn

    @staticmethod
    def _ensure_schema(conn: psycopg.Connection[dict[str, Any]]) -> None:
        with conn.transaction():
            conn.execute("""
            CREATE TABLE IF NOT EXISTS render_jobs (
              job_id TEXT PRIMARY KEY,
              series_id TEXT NOT NULL,
              episode_id TEXT NOT NULL,
              job_type TEXT NOT NULL,
              scene_id TEXT,
              status TEXT NOT NULL DEFAULT 'QUEUED',
              progress_pct INTEGER NOT NULL DEFAULT 0,
              current_frame INTEGER NOT NULL DEFAULT 0,
              total_frames INTEGER NOT NULL DEFAULT 0,
              message TEXT NOT NULL DEFAULT '',
              error_text TEXT,
              created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              started_at TIMESTAMPTZ,
              finished_at TIMESTAMPTZ,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """)
            conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_render_jobs_status_created
            ON render_jobs (status, created_at);
            """)

    @staticmethod
    def _serialize(row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        for key in ("created_at", "started_at", "finished_at", "updated_at"):
            if out.get(key) is not None:
                out[key] = out[key].isoformat()
        return out

    def enqueue_job(
        self,
        series_id: str,
        episode_id: str,
        job_type: str,
        scene_id: str | None = None,
        total_frames: int = 0,
    ) -> dict[str, Any]:
        if job_type not in VALID_JOB_TYPES:
            raise ValueError(f"Unsupported job_type: {job_type}")
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO render_jobs (
                      job_id, series_id, episode_id, job_type, scene_id,
                      status, progress_pct, current_frame, total_frames, message
                    )
                    VALUES (%s, %s, %s, %s, %s, 'QUEUED', 0, 0, %s, 'Queued for render worker')
                    RETURNING *
                    """,
                    (job_id, series_id, episode_id, job_type, scene_id, max(0, int(total_frames))),
                ).fetchone()
                return self._serialize(row)

    def claim_next_job(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            with conn.transaction():
                row = conn.execute("""
                    SELECT job_id FROM render_jobs
                    WHERE status = 'QUEUED'
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                """).fetchone()
                if not row:
                    return None
                claimed = conn.execute(
                    """
                    UPDATE render_jobs
                    SET status = 'RUNNING', started_at = NOW(), updated_at = NOW(),
                        message = 'Worker claimed job'
                    WHERE job_id = %s
                    RETURNING *
                    """,
                    (row["job_id"],),
                ).fetchone()
                return self._serialize(claimed)

    def update_progress(self, job_id: str, progress_pct: int, current_frame: int = 0, message: str = "") -> None:
        pct = max(0, min(100, int(progress_pct)))
        with self._connect() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    UPDATE render_jobs
                    SET progress_pct = %s, current_frame = %s, message = %s, updated_at = NOW()
                    WHERE job_id = %s AND status = 'RUNNING'
                    """,
                    (pct, max(0, int(current_frame)), message, job_id),
                )

    def complete_job(self, job_id: str, message: str = "Completed") -> None:
        with self._connect() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    UPDATE render_jobs
                    SET status = 'COMPLETED', progress_pct = 100, message = %s,
                        finished_at = NOW(), updated_at = NOW()
                    WHERE job_id = %s
                    """,
                    (message, job_id),
                )

    def fail_job(self, job_id: str, error_text: str) -> None:
        with self._connect() as conn:
            with conn.transaction():
                conn.execute(
                    """
                    UPDATE render_jobs
                    SET status = 'FAILED', error_text = %s, message = 'Job failed',
                        finished_at = NOW(), updated_at = NOW()
                    WHERE job_id = %s
                    """,
                    (error_text[:2000], job_id),
                )

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    UPDATE render_jobs
                    SET status = 'CANCELED', message = 'Canceled by user',
                        finished_at = NOW(), updated_at = NOW()
                    WHERE job_id = %s AND status IN ('QUEUED', 'RUNNING')
                    RETURNING *
                    """,
                    (job_id,),
                ).fetchone()
                return self._serialize(row) if row else None

    def list_jobs(self, series_id: str | None = None, episode_id: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if series_id:
            clauses.append("series_id = %s")
            params.append(series_id)
        if episode_id:
            clauses.append("episode_id = %s")
            params.append(episode_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(100, int(limit))))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM render_jobs {where} ORDER BY created_at DESC LIMIT %s",
                tuple(params),
            ).fetchall()
            return [self._serialize(r) for r in rows]
