from __future__ import annotations

import io
import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.search import SearchExecutionError, SearchExecutor, query_is_safe


class FakeResponse:
    def __init__(self, body: bytes):
        self.body = io.BytesIO(body)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, amount: int = -1) -> bytes:
        return self.body.read(amount)


def test_search_executor_parses_and_bounds_results(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return FakeResponse(
            json.dumps(
                {
                    "results": [
                        {
                            "title": "Useful result",
                            "url": "https://example.com/docs",
                            "content": " ".join(["snippet"] * 200),
                            "engine": "duckduckgo",
                            "score": 4,
                        },
                        {"title": "Local result", "url": "http://127.0.0.1:8000/ready", "content": "blocked"},
                        {"title": "Second public result", "url": "https://example.org/", "content": "ok"},
                    ]
                }
            ).encode("utf-8")
        )

    monkeypatch.setattr("org_control.search.urllib.request.urlopen", fake_urlopen)

    result = SearchExecutor(Settings(search_provider_url="http://searxng:8080")).search_web("agent org", limit=3)

    assert captured["url"] == "http://searxng:8080/search?q=agent+org&format=json"
    assert result["query"] == "agent org"
    assert len(result["results"]) == 2
    assert result["results"][0]["title"] == "Useful result"
    assert result["results"][0]["url"] == "https://example.com/docs"
    assert len(result["results"][0]["content"]) <= 600
    assert result["filtered_count"] == 1
    assert result["truncated"] is True


def test_search_executor_rejects_oversized_response(monkeypatch):
    monkeypatch.setattr(
        "org_control.search.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(b"x" * 33),
    )

    with pytest.raises(SearchExecutionError, match="exceeded"):
        SearchExecutor(Settings(search_response_max_bytes=32)).search_web("agent org")


def test_search_executor_maps_http_error(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url,
            403,
            "blocked",
            {},
            io.BytesIO(b'{"detail":"json format disabled"}'),
        )

    monkeypatch.setattr("org_control.search.urllib.request.urlopen", fail)

    with pytest.raises(SearchExecutionError, match="HTTP 403"):
        SearchExecutor(Settings()).search_web("agent org")


def test_search_executor_rejects_invalid_provider_json(monkeypatch):
    monkeypatch.setattr(
        "org_control.search.urllib.request.urlopen",
        lambda request, timeout: FakeResponse(b'{"not_results": []}'),
    )

    with pytest.raises(SearchExecutionError, match="invalid results"):
        SearchExecutor(Settings()).search_web("agent org")


def test_search_query_validation_blocks_secret_like_values():
    fake_token_query = "1234567890" + ":" + ("A" * 35)

    assert query_is_safe("agent frameworks")[0] is True
    assert query_is_safe("")[0] is False
    assert query_is_safe("x" * 513)[0] is False
    assert query_is_safe(fake_token_query)[0] is False


def test_search_endpoint_requires_gateway_token(tmp_path, monkeypatch):
    monkeypatch.setattr(SearchExecutor, "search_web", lambda self, query, limit=5: {"query": query, "results": [], "truncated": False, "filtered_count": 0})
    app = create_app(
        Settings(
            audit_dir=tmp_path / "audit",
            action_dir=tmp_path / "actions",
            org_control_gateway_token="gateway-token",
        )
    )
    client = TestClient(app)

    rejected = client.post("/v1/search", json={"query": "agent org"})
    accepted = client.post("/v1/search", headers={"X-Agent-Org-Token": "gateway-token"}, json={"query": "agent org"})

    assert rejected.status_code == 401
    assert accepted.status_code == 200
    assert accepted.json()["query"] == "agent org"
