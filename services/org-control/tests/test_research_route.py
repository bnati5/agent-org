from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.research.acquire import WebAcquisition

NOW = datetime(2026, 6, 9, tzinfo=UTC)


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
        return {
            "markdown": "456 Bright Ave. Rent is $2,550 per month. Central air conditioning.",
            "text": "",
            "final_url": url,
        }


def _client(tmp_path, monkeypatch, token: str = "") -> TestClient:
    def fake_build(settings, **kwargs):
        return WebAcquisition(settings=settings, search=FixedSearch(), browser=FixedBrowser(), now=NOW)

    monkeypatch.setattr("org_control.actions.build_web_acquisition", fake_build)
    app = create_app(
        Settings(
            audit_dir=tmp_path / "audit",
            action_dir=tmp_path / "actions",
            research_progress_dir=tmp_path / "research",
            org_control_gateway_token=token,
        )
    )
    return TestClient(app)


def test_research_run_route_returns_grounded_report(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post("/v1/research/run", json={"topic": "verified rentals near transit"})
    assert response.status_code == 200
    body = response.json()
    # The fetched page is in provenance; nothing fabricated reaches the client.
    assert body["provenance"] == ["https://site.example/listing/1"]
    assert body["action_id"]
    assert isinstance(body["verified"], list)
    assert isinstance(body["coverage_notes"], list) and body["coverage_notes"]


def test_research_run_route_blocks_secret_bearing_topic(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    leaked = "1234567890" + ":" + ("A" * 35)
    response = client.post("/v1/research/run", json={"topic": leaked})
    assert response.status_code == 400
    assert "secret" in response.json()["detail"]


def test_research_run_route_requires_gateway_token_when_set(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, token="gateway-token")
    rejected = client.post("/v1/research/run", json={"topic": "rentals"})
    accepted = client.post(
        "/v1/research/run",
        headers={"X-Agent-Org-Token": "gateway-token"},
        json={"topic": "rentals"},
    )
    assert rejected.status_code == 401
    assert accepted.status_code == 200
