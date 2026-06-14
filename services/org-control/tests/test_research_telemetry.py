"""Slice 2Y P15: research run telemetry.

Built after the 2026-06-12 live incident: the owner watched 24 minutes of bare
"still working" heartbeats with no visibility into the run. These tests lock the
contract: every pipeline stage emits a bounded, redacted event; the progress store
answers mid-run; model calls are counted and timed; the report and ledger carry a
post-hoc telemetry summary; and a failed run leaves a failed progress snapshot.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.llm import LLMResult
from org_control.main import create_app
from org_control.research import FetchedDoc, report_payload, run_research
from org_control.research.acquire import WebAcquisition
from org_control.research.trace import (
    EVENTS_MAX,
    PROGRESS_FILES_MAX,
    ProgressStore,
    ResearchTrace,
)

NOW = datetime(2026, 6, 12, tzinfo=UTC)

GOOD_DOC = FetchedDoc(
    url="https://realsite.example/listing/456",
    text=(
        "456 Bright Ave, Toronto\n"
        "Rent is $2,550 per month. Central air conditioning throughout. "
        "In-suite laundry. Posted 2026-06-02."
    ),
    fetched_at="2026-06-12T00:00:00Z",
    source_date="2026-06-02",
)

EXTRACTION_JSON = json.dumps(
    {
        "records": [
            {
                "title": "456 Bright Ave",
                "fields": {
                    "address": {"value": "456 Bright Ave", "quote": "456 Bright Ave, Toronto"},
                    "rent": {"value": "$2,550/month", "quote": "Rent is $2,550 per month"},
                },
            }
        ]
    }
)


class FakeLLM:
    def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
        if "extract structured fields" in system:
            return LLMResult(content=EXTRACTION_JSON, model_used="fake-model")
        return LLMResult(content="{}", model_used="fake-model")


def make_clock(step: float = 1.0):
    """A deterministic monotonic clock advancing ``step`` seconds per reading."""

    state = {"now": 0.0}

    def clock() -> float:
        state["now"] += step
        return state["now"]

    return clock


# --- ResearchTrace -----------------------------------------------------------------


def test_trace_records_ordered_events_counters_and_stage_seconds():
    snapshots: list[dict] = []
    trace = ResearchTrace("run-1", topic="find rentals", sink=snapshots.append, clock=make_clock())
    trace.emit("spec_compiled", entity="rental")
    trace.add("pages_fetched", 3)
    trace.emit("fetch_completed", fetched=3)
    trace.finish("completed", verified=1)

    stages = [event["stage"] for event in trace.events]
    assert stages == ["spec_compiled", "fetch_completed", "run_completed"]
    elapsed = [event["elapsed_seconds"] for event in trace.events]
    assert elapsed == sorted(elapsed)
    assert trace.counters["pages_fetched"] == 3
    # Time between events is attributed to the stage that was running until then.
    assert trace.stage_seconds["spec_compiled"] > 0
    assert trace.status == "completed"
    # Every emit pushed a snapshot to the sink.
    assert len(snapshots) == 3
    assert snapshots[-1]["stage"] == "run_completed"
    assert snapshots[-1]["status"] == "completed"
    assert snapshots[-1]["counters"]["pages_fetched"] == 3


def test_trace_event_list_is_bounded():
    trace = ResearchTrace("run-2", clock=make_clock())
    for index in range(EVENTS_MAX + 50):
        trace.emit("extract_page", page=index)
    assert len(trace.events) == EVENTS_MAX
    # The newest events are the ones kept.
    assert trace.events[-1]["detail"]["page"] == EVENTS_MAX + 49


def test_trace_redacts_secrets_in_topic_and_detail():
    snapshots: list[dict] = []
    secret = "api_key=sk-" + "a" * 24
    trace = ResearchTrace("run-3", topic=f"find rentals {secret}", sink=snapshots.append)
    trace.emit("spec_compiled", note=f"used {secret}")
    assert "sk-" not in trace.topic
    assert "[redacted]" in trace.topic
    assert "sk-" not in json.dumps(snapshots[-1])


def test_trace_sink_failure_never_breaks_the_run():
    def broken_sink(snapshot: dict) -> None:
        raise OSError("disk full")

    trace = ResearchTrace("run-4", sink=broken_sink)
    trace.emit("spec_compiled")
    assert trace.events[-1]["stage"] == "spec_compiled"


def test_wrapped_llm_counts_and_times_model_calls():
    trace = ResearchTrace("run-5", clock=make_clock(step=2.0))
    wrapped = trace.wrap_llm(FakeLLM())
    wrapped.complete(system="extract structured fields", prompt="page")
    wrapped.complete(system="other", prompt="page")
    assert trace.counters["model_calls"] == 2
    assert trace.counters["model_seconds"] > 0
    assert trace.wrap_llm(None) is None


# --- ProgressStore -----------------------------------------------------------------


def _store(tmp_path) -> ProgressStore:
    return ProgressStore(Settings(research_progress_dir=tmp_path / "research"))


def test_progress_store_round_trips_and_returns_latest(tmp_path):
    store = _store(tmp_path)
    store.write({"run_id": "first", "status": "completed", "stage": "run_completed"})
    store.write({"run_id": "second", "status": "running", "stage": "fetch_page"})
    assert store.read("first")["status"] == "completed"
    assert store.read("missing") is None
    assert store.latest()["run_id"] == "second"


def test_progress_store_prunes_old_files_and_survives_corruption(tmp_path):
    store = _store(tmp_path)
    for index in range(PROGRESS_FILES_MAX + 5):
        store.write({"run_id": f"run-{index:03d}", "status": "completed"})
    files = list((tmp_path / "research").glob("progress-*.json"))
    assert len(files) == PROGRESS_FILES_MAX
    # A torn file is reported absent and skipped by latest(), never raised.
    newest = max(files, key=lambda path: path.stat().st_mtime)
    newest.write_text("{not json", encoding="utf-8")
    assert store.read(newest.stem.removeprefix("progress-")) is None
    assert store.latest() is not None


def test_progress_store_redacts_snapshots_on_write(tmp_path):
    store = _store(tmp_path)
    store.write({"run_id": "leaky", "topic": "token=abc123secretvalue"})
    raw = store.read("leaky")
    assert "abc123secretvalue" not in json.dumps(raw)


# --- pipeline + acquisition events ---------------------------------------------------


def test_pipeline_emits_stage_events_and_attaches_telemetry_summary():
    snapshots: list[dict] = []
    trace = ResearchTrace("run-pipe", topic="rental", sink=snapshots.append, clock=make_clock())
    report = run_research(
        "Find a verified rental under $2,600 in Toronto",
        search_fn=lambda subqueries: [GOOD_DOC.url],
        fetch_fn=lambda urls: [GOOD_DOC] if urls else [],
        llm=FakeLLM(),
        settings=Settings(model_mode="live", research_max_results=1, research_cove_enabled=False),
        now=NOW,
        trace=trace,
    )
    stages = [event["stage"] for event in trace.events]
    for expected in (
        "spec_compiled",
        "plan_built",
        "round_started",
        "search_completed",
        "fetch_completed",
        "extract_page",
        "extract_completed",
        "guard_completed",
        "verify_completed",
        "run_completed",
    ):
        assert expected in stages, f"missing stage event {expected}"
    assert trace.counters["pages_fetched"] == 1
    assert trace.counters["pages_extracted"] == 1
    assert trace.counters["model_calls"] > 0
    # The report and therefore the ledger payload carry the post-hoc summary.
    assert report.telemetry["counters"]["pages_fetched"] == 1
    assert report.telemetry["status"] == "completed"
    payload = report_payload(report)
    assert payload["telemetry"]["counters"]["model_calls"] > 0
    # Live progress reached the sink while the run was in flight.
    assert any(snapshot["status"] == "running" for snapshot in snapshots)
    assert snapshots[-1]["status"] == "completed"


def test_pipeline_without_injected_trace_still_reports_telemetry():
    report = run_research(
        "Find a verified rental",
        search_fn=lambda subqueries: [GOOD_DOC.url],
        fetch_fn=lambda urls: [GOOD_DOC] if urls else [],
        llm=FakeLLM(),
        settings=Settings(model_mode="live", research_max_results=1, research_cove_enabled=False),
        now=NOW,
    )
    assert report.telemetry["counters"]["pages_fetched"] == 1


class FlakyBrowser:
    def extract_public_url(self, url: str, include_screenshot: bool = False):
        from org_control.browser import BrowserExecutionError

        if "broken" in url:
            raise BrowserExecutionError("fetch refused")
        return {"markdown": GOOD_DOC.text, "text": "", "final_url": url}


def test_acquisition_emits_per_page_fetch_and_obstacle_events():
    trace = ResearchTrace("run-acq", clock=make_clock())
    acquisition = WebAcquisition(
        settings=Settings(),
        search=None,
        browser=FlakyBrowser(),
        now=NOW,
        trace=trace,
    )
    docs = acquisition.fetch_fn(["https://site.example/broken/1", "https://site.example/listing/2"])
    assert len(docs) == 1
    stages = [event["stage"] for event in trace.events]
    assert stages.count("fetch_page") == 2
    assert "fetch_obstacle" in stages
    fetch_events = [event for event in trace.events if event["stage"] == "fetch_page"]
    assert fetch_events[0]["detail"]["page"] == 1
    assert fetch_events[0]["detail"]["of"] == 2
    obstacle = next(event for event in trace.events if event["stage"] == "fetch_obstacle")
    assert obstacle["detail"]["kind"] == "fetch_failed"


# --- route + executor ----------------------------------------------------------------


class FixedSearch:
    def search_web(self, query: str, limit: int = 5):
        return {
            "query": query,
            "results": [{"url": "https://site.example/listing/1", "title": "L1", "content": ""}],
            "truncated": False,
            "filtered_count": 0,
        }


class FixedBrowser:
    def extract_public_url(self, url: str, include_screenshot: bool = False):
        return {"markdown": GOOD_DOC.text, "text": "", "final_url": url}


def _client(tmp_path, monkeypatch, token: str = "") -> TestClient:
    def fake_build(settings, **kwargs):
        return WebAcquisition(
            settings=settings,
            search=FixedSearch(),
            browser=FixedBrowser(),
            now=NOW,
            trace=kwargs.get("trace"),
        )

    monkeypatch.setattr("org_control.actions.build_web_acquisition", fake_build)
    return TestClient(
        create_app(
            Settings(
                audit_dir=tmp_path / "audit",
                action_dir=tmp_path / "actions",
                research_progress_dir=tmp_path / "research",
                org_control_gateway_token=token,
            )
        )
    )


def test_research_run_writes_progress_readable_after_completion(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    run = client.post("/v1/research/run", json={"topic": "verified rentals near transit"})
    assert run.status_code == 200
    body = run.json()
    assert body["telemetry"]["counters"]["pages_fetched"] >= 1

    progress = client.get("/v1/research/progress")
    assert progress.status_code == 200
    snapshot = progress.json()
    assert snapshot["found"] is True
    assert snapshot["run_id"] == body["action_id"]
    assert snapshot["status"] == "completed"
    assert snapshot["counters"]["pages_fetched"] >= 1
    assert snapshot["events"]

    by_id = client.get("/v1/research/progress", params={"run_id": body["action_id"]})
    assert by_id.json()["run_id"] == body["action_id"]


def test_research_progress_route_reports_not_found_when_no_runs(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.get("/v1/research/progress")
    assert response.status_code == 200
    assert response.json()["found"] is False


def test_research_progress_route_requires_gateway_token_when_set(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, token="gateway-token")
    rejected = client.get("/v1/research/progress")
    accepted = client.get("/v1/research/progress", headers={"X-Agent-Org-Token": "gateway-token"})
    assert rejected.status_code == 401
    assert accepted.status_code == 200


def test_failed_research_run_leaves_failed_progress_snapshot(tmp_path, monkeypatch):
    def broken_build(settings, **kwargs):
        raise RuntimeError("acquisition exploded")

    monkeypatch.setattr("org_control.actions.build_web_acquisition", broken_build)
    client = TestClient(
        create_app(
            Settings(
                audit_dir=tmp_path / "audit",
                action_dir=tmp_path / "actions",
                research_progress_dir=tmp_path / "research",
            )
        )
    )
    run = client.post("/v1/research/run", json={"topic": "verified rentals"})
    assert run.status_code == 502
    progress = client.get("/v1/research/progress")
    snapshot = progress.json()
    assert snapshot["found"] is True
    assert snapshot["status"] == "failed"
    assert snapshot["stage"] == "run_failed"
