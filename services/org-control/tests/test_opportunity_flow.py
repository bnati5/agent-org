from __future__ import annotations

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.search import SearchExecutionError, SearchExecutor


def _settings(tmp_path, **overrides):
    values = {"audit_dir": tmp_path / "audit", "action_dir": tmp_path / "actions"}
    values.update(overrides)
    return Settings(**values)


def _fake_search(self, query, limit=5):
    return {
        "query": query,
        "results": [
            {
                "title": "Niche newsletter playbook",
                "url": "https://example.com/newsletter",
                "content": "How indie newsletters reach paid subscribers.",
                "engine": "duckduckgo",
                "score": 0.9,
            },
            {
                "title": "Print-on-demand store guide",
                "url": "https://example.com/pod",
                "content": "Starting a low-cost print-on-demand store.",
                "engine": "duckduckgo",
                "score": 0.7,
            },
        ][:limit],
        "truncated": False,
        "filtered_count": 0,
    }


def test_opportunity_scan_returns_ranked_report_with_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(SearchExecutor, "search_web", _fake_search)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/v1/opportunities/scan",
        json={"topic": "side hustles for developers", "max_leads": 2, "source": "control_room"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["topic"] == "side hustles for developers"
    assert body["engine_used"] == "builtin"
    assert body["report"]
    assert len(body["leads"]) == 2
    assert body["sources"] == ["https://example.com/newsletter", "https://example.com/pod"]
    assert body["model_used"] == "stub/agentorg-reason"
    workers_used = {stage["worker"] for stage in body["stages"]}
    assert {"scout_worker", "scrape_worker", "triage_worker", "verify_worker", "report_worker"} <= workers_used

    assert body["candidates"]
    top_candidate = body["candidates"][0]
    assert 0 <= top_candidate["score"] <= 100
    assert top_candidate["next_actions"]
    candidate_scores = [candidate["score"] for candidate in body["candidates"]]
    assert candidate_scores == sorted(candidate_scores, reverse=True)

    audit = client.get(f"/v1/audit/{body['request_id']}").json()["records"]
    event_types = [record["event_type"] for record in audit]
    assert "action_auto_approved" in event_types
    assert "action_executed" in event_types
    assert event_types.count("worker_return") >= 5  # scout + per-lead scrape/triage + verify + report


def test_opportunity_scan_candidates_have_structured_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(SearchExecutor, "search_web", _fake_search)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    body = client.post("/v1/opportunities/scan", json={"topic": "developer automation tools", "max_leads": 2}).json()

    assert body["candidates"]
    for candidate in body["candidates"]:
        assert candidate["title"]
        assert isinstance(candidate["score"], int)
        assert 0 <= candidate["score"] <= 100
        assert candidate["risk"] in {"low", "medium", "high"}
        assert candidate["next_actions"]
        assert candidate["source_urls"]


def test_opportunity_scan_degrades_gracefully_when_search_unavailable(tmp_path, monkeypatch):
    def _raise(self, query, limit=5):
        raise SearchExecutionError("search provider is unreachable")

    monkeypatch.setattr(SearchExecutor, "search_web", _raise)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    response = client.post("/v1/opportunities/scan", json={"topic": "weekend micro saas ideas"})

    assert response.status_code == 200
    body = response.json()
    assert body["report"]  # scout-only report still produced
    assert body["leads"] == []
    assert body["sources"] == []


def test_opportunity_scan_blocks_secret_bearing_topic(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)
    leaked = "1234567890" + ":" + ("A" * 35)

    response = client.post("/v1/opportunities/scan", json={"topic": leaked})

    assert response.status_code == 400
    assert "secret" in response.json()["detail"]


def test_opportunity_scan_dry_run_does_not_mutate_state(tmp_path):
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "opportunity_scan",
            "target": "etsy print on demand",
            "description": "Scan opportunities.",
            "risk": "low",
        },
    ).json()
    assert action["status"] == "approved"

    dry_run = client.post(f"/v1/actions/{action['action_id']}/execute", json={"actor": "org_control", "dry_run": True})

    assert dry_run.status_code == 200
    assert dry_run.json()["output"]["dry_run"] is True
    assert dry_run.json()["output"]["executor"] == "discovery"

    fetched = client.get(f"/v1/actions/{action['action_id']}").json()
    assert fetched["status"] == "approved"
    assert fetched["result"] is None


def test_work_items_lists_recent_actions(tmp_path, monkeypatch):
    monkeypatch.setattr(SearchExecutor, "search_web", _fake_search)
    app = create_app(_settings(tmp_path))
    client = TestClient(app)

    client.post("/v1/opportunities/scan", json={"topic": "freelance automation gigs", "max_leads": 1})

    response = client.get("/v1/work-items")

    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    scan_items = [item for item in items if item["action_type"] == "opportunity_scan"]
    assert scan_items
    assert scan_items[0]["status"] == "executed"
