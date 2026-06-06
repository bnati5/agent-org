from __future__ import annotations

import json
import urllib.error
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.deep_research import DeepResearchExecutionError, DeepResearchExecutor
from org_control.main import create_app
from org_control.search import SearchExecutor


def _settings(tmp_path, **overrides):
    values = {"audit_dir": tmp_path / "audit", "action_dir": tmp_path / "actions"}
    values.update(overrides)
    return Settings(**values)


def _fake_search(self, query, limit=5):
    return {
        "query": query,
        "results": [
            {
                "title": "Fallback source",
                "url": "https://example.com/fallback",
                "content": "Fallback built-in discovery result.",
                "engine": "searxng",
                "score": 0.8,
            }
        ],
        "truncated": False,
        "filtered_count": 0,
    }


def test_deep_research_executor_maps_worker_output(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    payload = {
        "topic": "local AI agent tools",
        "report": "Useful report\n\n* Example Source : https://example.com/source",
        "sources": [
            {"title": "Example Source", "url": "https://example.com/source"},
            {"title": "Blocked Source", "url": "http://127.0.0.1/private"},
        ],
        "model_used": "qwen3:8b",
        "engine_version": "local_deep_researcher:e1721099",
        "truncated": False,
        "config": {"search_api": "searxng", "fetch_full_page": False},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self, size):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: FakeResponse())

    result = DeepResearchExecutor(settings).scan(
        topic="local AI agent tools",
        max_leads=3,
        request_id="req-1",
        department="discovery",
    )

    assert result["engine_used"] == "local_deep_researcher"
    assert result["sources"] == ["https://example.com/source"]
    assert result["leads"][0]["title"] == "Example Source"
    assert result["candidates"][0]["source_urls"] == ["https://example.com/source"]
    assert result["stages"] == [{"worker": "local_deep_researcher", "model_used": "qwen3:8b"}]


def test_deep_research_executor_rejects_oversized_worker_response(tmp_path, monkeypatch):
    settings = _settings(tmp_path, deep_research_worker_response_max_bytes=10)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self, size):
            return b"x" * 11

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: FakeResponse())

    with pytest.raises(DeepResearchExecutionError, match="exceeded"):
        DeepResearchExecutor(settings).scan(topic="test", max_leads=1, request_id="req", department="discovery")


def test_deep_research_executor_maps_http_error(tmp_path, monkeypatch):
    settings = _settings(tmp_path)

    def _raise(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url,
            502,
            "bad gateway",
            hdrs=None,
            fp=BytesIO(b"worker down"),
        )

    monkeypatch.setattr("urllib.request.urlopen", _raise)

    with pytest.raises(DeepResearchExecutionError, match="HTTP 502"):
        DeepResearchExecutor(settings).scan(topic="test", max_leads=1, request_id="req", department="discovery")


def test_opportunity_scan_uses_local_deep_researcher_engine(tmp_path, monkeypatch):
    def _fake_scan(self, *, topic, max_leads, request_id, department):
        return {
            "topic": topic,
            "report": "Local deep researcher report.",
            "candidates": [
                {
                    "title": "Candidate",
                    "summary": "Summary",
                    "score": 80,
                    "time_to_test": "same day",
                    "cost": "free",
                    "legality": "public research only",
                    "risk": "low",
                    "evidence": ["evidence"],
                    "source_urls": ["https://example.com/source"],
                    "next_actions": ["verify"],
                }
            ],
            "leads": [
                {
                    "title": "Source",
                    "url": "https://example.com/source",
                    "snippet": "snippet",
                    "triage": "triage",
                    "score": 1.0,
                }
            ],
            "sources": ["https://example.com/source"],
            "stages": [{"worker": "local_deep_researcher", "model_used": "qwen3:8b"}],
            "model_used": "qwen3:8b",
            "engine_used": "local_deep_researcher",
            "truncated": False,
        }

    monkeypatch.setattr(DeepResearchExecutor, "scan", _fake_scan)
    app = create_app(_settings(tmp_path, discovery_engine="local_deep_researcher"))
    client = TestClient(app)

    response = client.post("/v1/opportunities/scan", json={"topic": "local AI agent tools"})

    assert response.status_code == 200
    body = response.json()
    assert body["engine_used"] == "local_deep_researcher"
    assert body["candidates"][0]["title"] == "Candidate"
    assert body["sources"] == ["https://example.com/source"]


def test_local_deep_researcher_failure_falls_back_to_builtin(tmp_path, monkeypatch):
    monkeypatch.setattr(SearchExecutor, "search_web", _fake_search)

    def _raise(self, *, topic, max_leads, request_id, department):
        raise DeepResearchExecutionError("worker unavailable")

    monkeypatch.setattr(DeepResearchExecutor, "scan", _raise)
    app = create_app(_settings(tmp_path, discovery_engine="local_deep_researcher"))
    client = TestClient(app)

    response = client.post("/v1/opportunities/scan", json={"topic": "developer automation ideas"})

    assert response.status_code == 200
    body = response.json()
    assert body["engine_used"] == "builtin_fallback"
    assert body["sources"] == ["https://example.com/fallback"]
    assert body["candidates"]
