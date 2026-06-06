from __future__ import annotations

from fastapi.testclient import TestClient

from deep_research_worker.config import Settings
from deep_research_worker.main import create_app
from deep_research_worker.models import ResearchResponse
from deep_research_worker.runner import LocalDeepResearcherRunner, sanitize_research_output


class FakeRunner:
    def run(self, topic: str, max_loops: int | None = None) -> ResearchResponse:
        return ResearchResponse(
            topic=topic,
            report="Report with source https://example.com/research",
            sources=[{"title": "Example research", "url": "https://example.com/research"}],
            model_used="fake-model",
            config={"search_api": "searxng", "fetch_full_page": False, "llm_provider": "ollama"},
        )


def test_health_does_not_require_live_model():
    client = TestClient(create_app(runner=FakeRunner()))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "deep-research-worker"}


def test_research_returns_bounded_response_from_runner():
    client = TestClient(create_app(runner=FakeRunner()))

    response = client.post("/v1/research", json={"topic": "local AI tools", "max_loops": 1})

    assert response.status_code == 200
    body = response.json()
    assert body["topic"] == "local AI tools"
    assert body["sources"][0]["url"] == "https://example.com/research"
    assert body["config"]["search_api"] == "searxng"
    assert body["config"]["fetch_full_page"] is False


def test_research_rejects_empty_or_oversized_topics():
    client = TestClient(create_app(runner=FakeRunner()))

    assert client.post("/v1/research", json={"topic": ""}).status_code == 422
    assert client.post("/v1/research", json={"topic": "x" * 513}).status_code == 422


def test_sanitize_output_redacts_and_bounds_report():
    settings = Settings(report_max_chars=80)
    raw = "secret 1234567890:" + ("A" * 35) + " source https://example.com/path " + ("z" * 200)

    response = sanitize_research_output("topic", raw, settings)

    assert "1234567890" not in response.report
    assert "[redacted]" in response.report
    assert response.truncated is True
    assert response.sources[0].url == "https://example.com/path"


def test_runner_forces_safe_config_and_environment(monkeypatch):
    monkeypatch.setenv("SEARCH_API", "duckduckgo")
    monkeypatch.setenv("FETCH_FULL_PAGE", "true")
    runner = LocalDeepResearcherRunner(Settings())

    config = runner._forced_config(max_loops=4)
    runner._force_environment(max_loops=4)

    assert config["search_api"] == "searxng"
    assert config["fetch_full_page"] is False
    assert config["llm_provider"] == "ollama"
    assert config["max_web_research_loops"] == 4
    import os

    assert os.environ["SEARCH_API"] == "searxng"
    assert os.environ["FETCH_FULL_PAGE"] == "false"
