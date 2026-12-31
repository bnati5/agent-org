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
import re
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

from org_control.audit import redact_text
from org_control.config import Settings

JOB_DETAIL_MAX_CHARS = 2_000
_TERMINAL = {"done", "failed", "interrupted"}
_SENSITIVE_KEY = re.compile(r"(token|password|secret|credential|api[_ -]?key|authorization|cookie)", re.I)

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
        self._secrets = sorted(filter(None, (
            settings.org_control_gateway_token, settings.human_approval_token, settings.litellm_api_key
        )), key=len, reverse=True)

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
                if self._executor is not None:
                    return 0  # Recovery is for startup, not live work.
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
        with self._lock:
            executor = self._executor
            self._executor = None
        if executor is not None:
            # Cancellation callbacks acquire the job lock.
            executor.shutdown(wait=False, cancel_futures=True)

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
        safe_detail = self._encode_detail(detail or {})
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO jobs (job_id, kind, status, action_id, created_at, updated_at, error, detail) "
                "VALUES (?, ?, 'queued', ?, ?, ?, NULL, ?)",
                (job_id, self._clean(str(kind))[:64], self._clean(action_id) if action_id else action_id,
                 now, now, safe_detail),
            )
            self._prune(conn)
            # The worker needs this lock to claim the row. Enqueue failure rolls back the insert.
            future = self._pool().submit(self._run, job_id, fn)
            conn.commit()

        def on_finished(result):
            if result.cancelled():
                self._set_status(job_id, "interrupted", error="cancelled on shutdown")

        future.add_done_callback(on_finished)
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

    def _clean(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[redacted]")
        return redact_text(text)

    def _sanitize(self, value):
        if isinstance(value, dict):
            return {
                self._clean(str(key)): "[redacted]" if _SENSITIVE_KEY.search(str(key))
                else self._sanitize(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self._sanitize(item) for item in value]
        return self._clean(value) if isinstance(value, str) else value

    def _encode_detail(self, detail: dict) -> str:
        try:
            encoded = json.dumps(self._sanitize(detail), allow_nan=False)
        except (ValueError, TypeError, RecursionError):
            return "{}"
        return encoded if len(encoded) <= JOB_DETAIL_MAX_CHARS else '{"truncated":true}'

    def _run(self, job_id: str, fn: Callable[[], object]) -> None:
        if not self._set_status(job_id, "running"):
            return
        try:
            fn()
        except BaseException as error:  # any failure becomes a clean failed record, never a hang
            self._set_status(job_id, "failed", error=self._clean(str(error))[:240])
            return
        self._set_status(job_id, "done")

    def _set_status(self, job_id: str, status: str, *, error: str | None = None) -> bool:
        expected = "running" if status in {"done", "failed"} else "queued"
        with self._lock, closing(self._connect()) as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ?, error = COALESCE(?, error) "
                "WHERE job_id = ? AND status = ?",
                (status, _now_iso(), error, job_id, expected),
            )
            if status in _TERMINAL:
                self._prune(conn)
            conn.commit()
            return cursor.rowcount == 1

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
        try:
            conn.row_factory = sqlite3.Row
            conn.execute(_CREATE_TABLE)
        except BaseException:
            conn.close()
            raise
        return conn

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        data = dict(row)
        for key in ("kind", "action_id", "error"):
            if data[key]:
                data[key] = self._clean(data[key])
        detail = data.pop("detail")
        data["detail"] = {}
        if isinstance(detail, str) and 0 < len(detail) <= JOB_DETAIL_MAX_CHARS:
            try:
                parsed = json.loads(detail)
                if isinstance(parsed, dict):
                    data["detail"] = json.loads(self._encode_detail(parsed))
            except (ValueError, RecursionError):
                pass
        return data
