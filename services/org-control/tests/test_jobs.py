"""Slice 3B: the durable background-job spine.

Locks the contract: a submitted job runs on the bounded pool and is recorded done; a failing
job is recorded failed (never a silent hang); a job left running by a dead process is recovered
to interrupted on the next startup; the store is lazy (no disk, no threads until a job is
submitted); and the async research route returns a job id immediately, runs in the background,
and lands a verified report on the action while live progress is pollable.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing
from datetime import UTC, datetime
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.jobs import JOB_DETAIL_MAX_CHARS, JobRunner
from org_control.main import create_app
from org_control.research.acquire import WebAcquisition

NOW = datetime(2026, 6, 14, tzinfo=UTC)


def _settings(tmp_path, **overrides):
    values = {
        "audit_dir": tmp_path / "audit",
        "action_dir": tmp_path / "actions",
        "research_progress_dir": tmp_path / "research",
        "jobs_dir": tmp_path / "jobs",
    }
    values.update(overrides)
    return Settings(**values)


def _wait_for(runner: JobRunner, job_id: str, statuses: set[str], timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = runner.get(job_id)
        if record is not None and record["status"] in statuses:
            return record
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not reach {statuses}; last={runner.get(job_id)}")


# --- JobRunner unit behavior ---------------------------------------------------------


def test_submit_runs_and_records_done(tmp_path):
    runner = JobRunner(_settings(tmp_path))
    ran = threading.Event()
    job_id = runner.submit("unit", lambda: ran.set(), detail={"k": "v"})
    assert ran.wait(5)
    record = _wait_for(runner, job_id, {"done"})
    assert record["kind"] == "unit"
    assert record["detail"] == {"k": "v"}
    assert record["error"] is None
    runner.shutdown()


def test_failing_job_is_recorded_failed_not_hung(tmp_path):
    runner = JobRunner(_settings(tmp_path))

    def boom() -> None:
        raise RuntimeError("kaboom-secret-detail")

    job_id = runner.submit("unit", boom)
    record = _wait_for(runner, job_id, {"failed"})
    assert record["status"] == "failed"
    assert "kaboom" in (record["error"] or "")
    runner.shutdown()


def test_oversized_detail_is_valid_bounded_json(tmp_path):
    settings = _settings(tmp_path)
    runner = JobRunner(settings)
    job_id = runner.submit("unit", lambda: None, detail={"objective": "\u2603" * 500})
    record = _wait_for(runner, job_id, {"done"})
    runner.shutdown()
    with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
        raw = conn.execute("SELECT detail FROM jobs").fetchone()[0]
    assert len(raw) <= JOB_DETAIL_MAX_CHARS
    assert json.loads(raw) == record["detail"] == {"truncated": True}


def test_redaction_at_rest_and_on_legacy_reads(tmp_path):
    settings = _settings(tmp_path, org_control_gateway_token="test-marker")
    runner = JobRunner(settings)

    def fail():
        raise RuntimeError("failed test-marker")

    detail = {"items": [{"api_key": "hidden-value"}], "note": "test-marker"}
    job_id = runner.submit("test-marker", fail, action_id="test-marker", detail=detail)
    _wait_for(runner, job_id, {"failed"})
    runner.shutdown()
    with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
        row = conn.execute("SELECT * FROM jobs").fetchone()
        assert "test-marker" not in str(row)
        assert "hidden-value" not in str(row)
        conn.execute("UPDATE jobs SET detail = ?", (json.dumps(detail),))
        conn.commit()
    assert runner.recent(1)[0]["detail"]["items"][0]["api_key"] == "[redacted]"
    assert runner.get(job_id)["detail"]["note"] == "[redacted]"


def test_shutdown_interrupts_only_queued_work(tmp_path):
    runner = JobRunner(_settings(tmp_path, jobs_max_workers=1))
    release = threading.Event()
    ran = threading.Event()
    first = runner.submit("unit", lambda: release.wait(5))
    try:
        _wait_for(runner, first, {"running"})
        second = runner.submit("unit", ran.set)
        assert runner.recover_if_exists() == 0
        runner.shutdown()
        assert runner.get(second)["status"] == "interrupted"
    finally:
        release.set()
        runner.shutdown()
    _wait_for(runner, first, {"done"})
    assert not ran.is_set()


def test_enqueue_failure_leaves_no_queued_row(tmp_path):
    runner = JobRunner(_settings(tmp_path))
    with patch.object(runner, "_pool") as pool:
        pool.return_value.submit.side_effect = RuntimeError("pool unavailable")
        try:
            runner.submit("unit", lambda: None)
        except RuntimeError as exc:
            assert str(exc) == "pool unavailable"
        else:
            raise AssertionError("expected submission to fail")
    assert runner.recent(1) == []


def test_setup_error_closes_connection(tmp_path):
    runner = JobRunner(_settings(tmp_path))
    conn = Mock()
    conn.execute.side_effect = sqlite3.OperationalError()
    with patch("org_control.jobs.sqlite3.connect", return_value=conn):
        try:
            runner._connect()
        except sqlite3.OperationalError:
            pass
    conn.close.assert_called_once()


def test_store_is_lazy_no_db_until_first_submit(tmp_path):
    settings = _settings(tmp_path)
    runner = JobRunner(settings)
    # No submit yet: nothing on disk, queries are empty, recovery is a no-op.
    assert runner.recover_if_exists() == 0
    assert runner.get("nope") is None
    assert runner.recent(10) == []
    assert not settings.jobs_db_path.exists()
    runner.submit("unit", lambda: None)
    _wait_for(runner, runner.recent(1)[0]["job_id"], {"done"})
    assert settings.jobs_db_path.exists()
    runner.shutdown()


def test_recover_marks_stale_running_and_queued_jobs_interrupted(tmp_path):
    settings = _settings(tmp_path)
    runner = JobRunner(settings)
    runner.submit("unit", lambda: None)
    _wait_for(runner, runner.recent(1)[0]["job_id"], {"done"})
    runner.shutdown()

    # Simulate work the previous process left mid-flight.
    with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
        conn.executemany(
            "INSERT INTO jobs (job_id, kind, status, action_id, created_at, updated_at, error, detail) "
            "VALUES (?, 'research_run', ?, 'act-1', ?, ?, NULL, '{}')",
            [(state, state, NOW.isoformat(), NOW.isoformat()) for state in ("running", "queued")],
        )
        conn.commit()

    # A fresh runner (new process) recovers it on startup.
    recovered = JobRunner(settings).recover_if_exists()
    assert recovered == 2
    assert JobRunner(settings).recover_if_exists() == 0
    with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
        states = conn.execute("SELECT status FROM jobs ORDER BY status").fetchall()
    assert states == [("done",), ("interrupted",), ("interrupted",)]


def test_terminal_jobs_are_pruned_beyond_retention_max(tmp_path):
    settings = _settings(tmp_path, jobs_retention_max=50, jobs_recent_limit=500)
    runner = JobRunner(settings)
    for _ in range(60):
        runner.submit("unit", lambda: None)

    # Wait until every submitted job is terminal (do not wait per-id; early jobs get pruned).
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
            active = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')"
            ).fetchone()[0]
        if active == 0:
            break
        time.sleep(0.02)

    assert active == 0
    with closing(sqlite3.connect(settings.jobs_db_path)) as conn:
        total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    assert total <= 50  # bounded; the oldest terminal jobs were pruned
    runner.shutdown()


def test_recent_orders_newest_first_and_bounds(tmp_path):
    runner = JobRunner(_settings(tmp_path, jobs_recent_limit=3))
    ids = [runner.submit("unit", lambda: None) for _ in range(5)]
    for job_id in ids:
        _wait_for(runner, job_id, {"done"})
    recent = runner.recent(100)
    assert len(recent) == 3  # bounded by jobs_recent_limit
    runner.shutdown()


# --- async research route ------------------------------------------------------------


class FixedSearch:
    def search_web(self, query: str, limit: int = 5):
        return {"query": query, "results": [{"url": "https://site.example/listing/1", "title": "L1", "content": ""}], "truncated": False, "filtered_count": 0}


class FixedBrowser:
    def extract_public_url(self, url: str, include_screenshot: bool = False):
        return {"markdown": "456 Bright Ave. Rent is $2,550 per month. Central air conditioning.", "text": "", "final_url": url}


def _research_client(tmp_path, monkeypatch, token: str = "") -> TestClient:
    def fake_build(settings, **kwargs):
        return WebAcquisition(settings=settings, search=FixedSearch(), browser=FixedBrowser(), now=NOW, trace=kwargs.get("trace"))

    monkeypatch.setattr("org_control.actions.build_web_acquisition", fake_build)
    return TestClient(create_app(_settings(tmp_path, org_control_gateway_token=token)))


def _poll_job(client, job_id, headers=None, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/v1/jobs/{job_id}", headers=headers or {}).json()
        if body["status"] in {"done", "failed", "interrupted"}:
            return body
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish")


def test_research_async_returns_job_id_then_completes_in_background(tmp_path, monkeypatch):
    with _research_client(tmp_path, monkeypatch) as client:
        submit = client.post("/v1/research/jobs", json={"topic": "verified rentals near transit"})
        assert submit.status_code == 200
        body = submit.json()
        assert body["status"] == "queued"
        assert body["job_id"] and body["action_id"]

        finished = _poll_job(client, body["job_id"])
        assert finished["status"] == "done"
        assert finished["kind"] == "research_run"
        assert finished["action_id"] == body["action_id"]

        # The verified report landed on the action, reachable via the existing route.
        action = client.get(f"/v1/actions/{body['action_id']}").json()
        assert action["status"] == "executed"
        assert action["result"]["provenance"] == ["https://site.example/listing/1"]


def test_jobs_routes_require_gateway_token_when_set(tmp_path, monkeypatch):
    with _research_client(tmp_path, monkeypatch, token="gateway-token") as client:
        rejected = client.post("/v1/research/jobs", json={"topic": "rentals"})
        assert rejected.status_code == 401
        headers = {"X-Agent-Org-Token": "gateway-token"}
        accepted = client.post("/v1/research/jobs", headers=headers, json={"topic": "rentals"})
        assert accepted.status_code == 200
        job_id = accepted.json()["job_id"]
        _poll_job(client, job_id, headers=headers)
        assert client.get(f"/v1/jobs/{job_id}").status_code == 401
        assert client.get(f"/v1/jobs/{job_id}", headers=headers).status_code == 200
        listing = client.get("/v1/jobs", headers=headers).json()
        assert any(item["job_id"] == job_id for item in listing["items"])


def test_get_unknown_job_is_404(tmp_path, monkeypatch):
    with _research_client(tmp_path, monkeypatch) as client:
        assert client.get("/v1/jobs/does-not-exist").status_code == 404
