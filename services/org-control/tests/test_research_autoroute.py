"""P2: research-shaped free-form requests must route to the grounded department.

This locks the fix for the original incident path: a constraint-rich rental request sent as
free-form chat (no tool call) must never be answered by a bare LLM completion. org-control
itself detects the shape and forces the grounded research pipeline, so a small chat model's
tool choice can never reach the confabulation path.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.main import create_app
from org_control.model_routing import request_is_research_shaped
from org_control.models import ActionProposalRequest
from org_control.policies import evaluate_action_proposal
from org_control.research.acquire import WebAcquisition
from org_control.research.report import format_report_text

NOW = datetime(2026, 6, 9, tzinfo=UTC)

RENTAL_REQUEST = (
    "I need help finding a better rental apartment or condo for me and my wife in Toronto. "
    "Ideal rent: $2,400 to $2,600/month. Must have air conditioning, a good building gym, "
    "and easy TTC access to the Financial District."
)


class FixedSearch:
    def search_web(self, query: str, limit: int = 5):
        return {
            "query": query,
            "results": [{"url": "https://realsite.example/listing/1", "title": "L1", "content": ""}],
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


def _client(tmp_path, monkeypatch, **settings_overrides) -> TestClient:
    def fake_build(settings, **kwargs):
        return WebAcquisition(settings=settings, search=FixedSearch(), browser=FixedBrowser(), now=NOW)

    monkeypatch.setattr("org_control.actions.build_web_acquisition", fake_build)
    settings = Settings(
        audit_dir=tmp_path / "audit",
        action_dir=tmp_path / "actions",
        memory_dir=tmp_path / "memory",
        research_progress_dir=tmp_path / "research",
        **settings_overrides,
    )
    return TestClient(create_app(settings))


# --- classifier ---------------------------------------------------------------------


def test_rental_request_is_research_shaped():
    assert request_is_research_shaped(RENTAL_REQUEST)


def test_explicit_verified_or_deep_research_phrases_trigger():
    assert request_is_research_shaped("Do deep research on this. Only return real listings.")
    assert request_is_research_shaped("Give me exact links, do not invent anything")


def test_non_research_requests_are_not_hijacked():
    assert not request_is_research_shaped("Summarize this email thread for me.")
    assert not request_is_research_shaped("Plan the implementation steps for the new API.")
    assert not request_is_research_shaped("Find the bug in my repo and patch it.")


def test_shopping_style_request_triggers():
    assert request_is_research_shaped("research the best laptop under $1,500 for video editing")


# --- the autoroute ------------------------------------------------------------------


def test_research_shaped_org_request_routes_to_grounded_department(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/v1/org/request", json={"message": RENTAL_REQUEST, "department": "phase0"}
    )
    assert response.status_code == 200
    body = response.json()
    # Answered by the research department, not the free-form supervisor.
    assert body["manager"] == "research_department"
    assert "Grounded research" in body["final_response"]
    # The fetched URL is real provenance; the stub supervisor text never appears.
    assert "https://realsite.example/listing/1" in body["final_response"]
    assert "Research summary:" not in body["final_response"]
    assert body["workers"][0]["agent"] == "grounded_research"


def test_autoroute_writes_an_audit_record(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/v1/org/request", json={"message": RENTAL_REQUEST, "department": "phase0"}
    )
    records = client.get(f"/v1/audit/{response.json()['request_id']}").json()["records"]
    assert any(record["event_type"] == "research_autoroute" for record in records)


def test_non_research_request_still_uses_supervisor(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/v1/org/request",
        json={"message": "Plan the next implementation step.", "department": "phase0"},
    )
    assert response.json()["manager"] == "executive_manager"


def test_autoroute_can_be_disabled_by_setting(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, research_autoroute=False)
    response = client.post(
        "/v1/org/request", json={"message": RENTAL_REQUEST, "department": "phase0"}
    )
    assert response.json()["manager"] == "executive_manager"


def test_autoroute_falls_back_to_supervisor_when_research_fails(tmp_path, monkeypatch):
    def broken_build(settings, **kwargs):
        raise RuntimeError("acquisition exploded")

    monkeypatch.setattr("org_control.actions.build_web_acquisition", broken_build)
    settings = Settings(
        audit_dir=tmp_path / "audit",
        action_dir=tmp_path / "actions",
        memory_dir=tmp_path / "memory",
        research_progress_dir=tmp_path / "research",
    )
    client = TestClient(create_app(settings))
    response = client.post(
        "/v1/org/request", json={"message": RENTAL_REQUEST, "department": "phase0"}
    )
    # Research executor failed; the org still answers via the supervisor path.
    assert response.status_code == 200
    assert response.json()["manager"] == "executive_manager"


# --- full-topic payload policy --------------------------------------------------------


def test_long_topic_travels_in_payload_and_passes_policy():
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="research_run",
            target="bounded short target",
            description="x",
            risk="low",
            payload={"topic_full": "constraints " * 300},  # long but under the cap
        )
    )
    assert decision.allowed is True


def test_secret_bearing_full_topic_is_blocked():
    leaked = "my api_key = sk-" + "A" * 40
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="research_run",
            target="bounded short target",
            description="x",
            risk="low",
            payload={"topic_full": leaked},
        )
    )
    assert decision.allowed is False
    assert "secret" in decision.reason


def test_oversized_full_topic_is_blocked():
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="research_run",
            target="bounded short target",
            description="x",
            risk="low",
            payload={"topic_full": "x" * 9_000},
        )
    )
    assert decision.allowed is False
    assert "too long" in decision.reason


# --- formatter -----------------------------------------------------------------------


def test_format_report_text_renders_verified_and_unverified_sections():
    payload = {
        "objective": "find rentals",
        "verified": [
            {
                "title": "Real Listing",
                "primary_url": "https://realsite.example/listing/1",
                "support_score": 0.8,
                "freshness": "fresh",
                "fields": [
                    {"field": "rent", "value": "$2,550/month"},
                    {"field": "gym", "value": "Unknown"},
                ],
                "verification_notes": [],
            }
        ],
        "could_not_verify": [
            {"title": "Thin Page", "primary_url": "https://portal.example/search"}
        ],
        "coverage_notes": ["verified 1 of a target 3"],
        "questions_for_user": [],
    }
    text = format_report_text(payload)
    assert "Real Listing" in text
    assert "rent: $2,550/month" in text
    assert "gym: Unknown" in text
    assert "Could not verify (1)" in text
    assert "verified 1 of a target 3" in text


def test_format_report_text_is_honest_when_nothing_verified():
    text = format_report_text({"objective": "x", "verified": [], "could_not_verify": []})
    assert "No result could be fully verified" in text
    assert "Nothing is invented" in text
