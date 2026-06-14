"""Durable background-job spine (Slice 3B).

Long operations (a grounded research run, a paused signup) should not hold a request thread
open for minutes. This is the substrate: a job is submitted, runs on a bounded worker pool, and
its lifecycle is recorded durably so the owner can poll it and so a crash leaves a clean record
rather than a silent hang.

Deliberate tool choices (do not reinvent the wheel, do not over-build infra):

- Durability uses the standard-library ``sqlite3``. A broker-backed queue (Celery, RQ,
  Dramatiq) would add Redis and a separate worker process for zero benefit in a single-process,
  loopback, single-GPU personal app. SQLite is the right weight here; if scale ever demands a
  broker, ``huey``/``arq`` are the upgrade path.
- Execution uses the standard-library ``concurrent.futures.ThreadPoolExecutor`` for a bounded
  pool. Workers are capped low because the single resident model on the 8 GB GPU serializes
  heavy work anyway (``docs/model-strategy.md``).
- The DB uses the default rollback journal plus a busy timeout and a process-level write lock,
  not WAL, because WAL over a Windows/WSL2 bind mount is unreliable. A named Docker volume is
  the production hardening (see ``docs/phase3-autonomous-org.md`` Slice 3B).

Everything is lazy: the DB and the thread pool are created only when a job is first submitted,
so the rest of the test suite (which never submits a job) never touches disk or spawns threads.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

from org_control.audit import redact_text, redact_value
from org_control.config import Settings

JOB_DETAIL_MAX_CHARS = 2_000
_TERMINAL = {"done", "failed", "interrupted"}

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    action_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error TEXT,
    detail TEXT
)
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class JobRunner:
    """Submit work to a bounded pool and record its lifecycle durably in SQLite."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._db_path = settings.jobs_db_path
        self._lock = threading.Lock()
        self._executor: ThreadPoolExecutor | None = None

    # --- lifecycle ----------------------------------------------------------------

    def recover_if_exists(self) -> int:
        """Mark jobs left ``queued``/``running`` by a dead process as ``interrupted``.

        Only touches disk if the DB already exists, so a fresh app (every test that never
        submits a job) creates nothing. Returns the number of jobs recovered.
        """

        if not self._db_path.exists():
            return 0
        try:
            with self._lock, closing(self._connect()) as conn:
                cursor = conn.execute(
                    "UPDATE jobs SET status = 'interrupted', updated_at = ?, "
                    "error = COALESCE(error, 'interrupted by restart') "
                    "WHERE status IN ('queued', 'running')",
                    (_now_iso(),),
                )
                self._prune(conn)
                conn.commit()
                return cursor.rowcount or 0
        except sqlite3.Error:
            return 0

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    # --- submit and query ----------------------------------------------------------

    def submit(
        self,
        kind: str,
        fn: Callable[[], object],
        *,
        action_id: str | None = None,
        detail: dict | None = None,
    ) -> str:
        """Record a queued job and run ``fn`` on the pool. Returns the job id immediately."""

        job_id = uuid4().hex
        now = _now_iso()
        safe_detail = json.dumps(redact_value(detail or {}), ensure_ascii=True)[:JOB_DETAIL_MAX_CHARS]
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO jobs (job_id, kind, status, action_id, created_at, updated_at, error, detail) "
                "VALUES (?, ?, 'queued', ?, ?, ?, NULL, ?)",
                (job_id, str(kind)[:64], action_id, now, now, safe_detail),
            )
            self._prune(conn)
            conn.commit()
            # Pool creation and the enqueue happen under the same lock, so two concurrent
            # submits can never build two executors (and _pool stays lock-free, so there is
            # no re-entrant acquisition of the non-reentrant lock).
            self._pool().submit(self._run, job_id, fn)
        return job_id

    def get(self, job_id: str) -> dict | None:
        if not self._db_path.exists():
            return None
        try:
            with closing(self._connect()) as conn:
                row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        except sqlite3.Error:
            return None
        return self._row_to_dict(row) if row is not None else None

    def recent(self, limit: int) -> list[dict]:
        if not self._db_path.exists():
            return []
        bounded = max(1, min(limit, self._settings.jobs_recent_limit))
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (bounded,)
                ).fetchall()
        except sqlite3.Error:
            return []
        return [self._row_to_dict(row) for row in rows]

    # --- internals -----------------------------------------------------------------

    def _run(self, job_id: str, fn: Callable[[], object]) -> None:
        self._set_status(job_id, "running")
        try:
            fn()
        except BaseException as error:  # any failure becomes a clean failed record, never a hang
            self._set_status(job_id, "failed", error=redact_text(str(error))[:240])
            return
        self._set_status(job_id, "done")

    def _set_status(self, job_id: str, status: str, *, error: str | None = None) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ?, error = COALESCE(?, error) WHERE job_id = ?",
                (status, _now_iso(), error, job_id),
            )
            conn.commit()

    def _prune(self, conn: sqlite3.Connection) -> None:
        """Drop terminal jobs beyond the newest ``jobs_retention_max`` rows.

        Keeps the table bounded forever. Non-terminal jobs (queued/running) are never deleted;
        restart recovery cleans those. Runs inside the caller's transaction (same connection and
        lock), so it adds no new disk work and preserves the lazy contract: it only ever runs
        when a job is being written.
        """

        conn.execute(
            "DELETE FROM jobs WHERE status IN ('done', 'failed', 'interrupted') "
            "AND job_id NOT IN (SELECT job_id FROM jobs ORDER BY created_at DESC LIMIT ?)",
            (self._settings.jobs_retention_max,),
        )

    def _pool(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=self._settings.jobs_max_workers, thread_name_prefix="org-job"
            )
        return self._executor

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            self._db_path,
            timeout=self._settings.jobs_busy_timeout_seconds,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(self._settings.jobs_busy_timeout_seconds * 1000)}")
        conn.execute(_CREATE_TABLE)
        return conn

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        data = dict(row)
        detail = data.get("detail")
        if isinstance(detail, str) and detail:
            try:
                data["detail"] = json.loads(detail)
            except ValueError:
                data["detail"] = {}
        else:
            data["detail"] = {}
        return data
