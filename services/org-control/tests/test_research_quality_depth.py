"""P6 stage 1 (relevance selection) and P11 depth tests (multi-round, honest N-of-M,
dry-run and failure paths, newline preservation).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from org_control.config import Settings
from org_control.llm import LLMResult
from org_control.main import create_app
from org_control.models import ActionExecuteRequest, ActionProposalRequest
from org_control.research import FetchedDoc, ResearchSpec, run_research
from org_control.research.extract import select_relevant_text
from org_control.research.spec import FieldSpec

NOW = datetime(2026, 6, 9, tzinfo=UTC)

BOILERPLATE = "Menu About Careers Cookie policy and other navigation items galore\n" * 260
LONG_PAGE_TEXT = (
    "CAPview Apartments official site\n"
    + BOILERPLATE  # ~17k chars of nav before the facts
    + "Unit 904: spacious two bedroom.\n"
    + "Rent is $2,650 per month. Central air conditioning included.\n"
    + "Posted 2026-06-05.\n"
)


def _spec() -> ResearchSpec:
    return ResearchSpec(
        objective="find rentals",
        entity="rental listing",
        fields=[FieldSpec(name="rent", required=True), FieldSpec(name="address", required=False)],
    )


# --- P6 stage 1: relevance selection -------------------------------------------------


def test_select_relevant_text_keeps_late_facts_within_budget():
    selected = select_relevant_text(LONG_PAGE_TEXT, _spec(), budget=12_000)
    assert len(selected) <= 12_000
    # The rent fact sits past 12k in the raw page but survives selection.
    assert "Rent is $2,650 per month" in selected
    # Page identity head is kept.
    assert "CAPview Apartments official site" in selected


def test_select_relevant_text_passes_short_pages_through():
    short = "Tiny page. Rent is $1,000."
    assert select_relevant_text(short, _spec()) == short


def test_select_relevant_text_falls_back_on_one_giant_paragraph():
    giant = "x" * 30_000  # no newlines, no digits beyond none, nothing relevant
    selected = select_relevant_text(giant, _spec(), budget=12_000)
    assert selected == giant[:12_000]


def test_fetched_doc_preserves_newlines_for_paragraph_logic():
    doc = FetchedDoc(url="https://x.example/a", text="Line one\nRent is $2,500\nLine three")
    assert "\n" in doc.text
    assert doc.text.splitlines()[1] == "Rent is $2,500"


def test_long_page_fact_verifies_end_to_end():
    """The fact past the 12k boundary becomes a verified, quoted field."""

    class LateFactLLM:
        def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
            if "research planning assistant" in system:
                return LLMResult(
                    content=json.dumps(
                        {"entity": "rental listing", "fields": [{"name": "rent", "required": True}]}
                    ),
                    model_used="fake-model",
                )
            if "extract structured fields" in system:
                # The model can only quote what it was shown: assert the fact reached it.
                assert "Rent is $2,650 per month" in prompt
                return LLMResult(
                    content=json.dumps(
                        {"records": [{"rent": {"value": "$2,650/month", "quote": "Rent is $2,650 per month"}}]}
                    ),
                    model_used="fake-model",
                )
            return LLMResult(content="{}", model_used="fake-model")

    doc = FetchedDoc(
        url="https://capview.example/unit-904",
        text=LONG_PAGE_TEXT,
        fetched_at="2026-06-09T00:00:00Z",
    )
    report = run_research(
        "rental listing",
        search_fn=lambda _q: [doc.url],
        fetch_fn=lambda urls: [doc] if doc.url in urls else [],
        llm=LateFactLLM(),
        settings=Settings(model_mode="live", research_max_results=1, research_cove_enabled=False),
        now=NOW,
    )
    assert len(report.verified) == 1
    assert report.verified[0].record.field_map()["rent"].value == "$2,650/month"


# --- P11: multi-round corrective loop -------------------------------------------------


GOOD_DOC = FetchedDoc(
    url="https://realsite.example/good",
    text="77 Good St.\nRent is $2,400 per month.\nPosted 2026-06-01.",
    fetched_at="2026-06-09T00:00:00Z",
)
THIN_DOC = FetchedDoc(
    url="https://portal.example/thin",
    text="Generic landing page with no per-unit details at all, contact us for info.",
    fetched_at="2026-06-09T00:00:00Z",
)


class RoundAwareLLM:
    def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
        if "research planning assistant" in system:
            return LLMResult(
                content=json.dumps(
                    {"entity": "rental listing", "fields": [{"name": "rent", "required": True}]}
                ),
                model_used="fake-model",
            )
        if "extract structured fields" in system and "realsite.example/good" in prompt:
            return LLMResult(
                content=json.dumps(
                    {"records": [{"rent": {"value": "$2,400/month", "quote": "Rent is $2,400 per month"}}]}
                ),
                model_used="fake-model",
            )
        return LLMResult(content=json.dumps({"records": []}), model_used="fake-model")


def test_corrective_round_finds_the_missing_evidence():
    calls: list[list[str]] = []

    def search_fn(subqueries):
        calls.append([sq.query for sq in subqueries])
        # Round 1 surfaces only the thin portal; round 2 (targeted) surfaces the real page.
        return [THIN_DOC.url] if len(calls) == 1 else [GOOD_DOC.url, THIN_DOC.url]

    def fetch_fn(urls):
        by_url = {GOOD_DOC.url: GOOD_DOC, THIN_DOC.url: THIN_DOC}
        return [by_url[url] for url in urls if url in by_url]

    report = run_research(
        "rental listing",
        search_fn=search_fn,
        fetch_fn=fetch_fn,
        llm=RoundAwareLLM(),
        settings=Settings(model_mode="live", research_max_results=1, research_cove_enabled=False),
        now=NOW,
    )
    assert report.rounds_run == 2
    assert len(report.verified) == 1
    assert report.verified[0].record.primary_url == GOOD_DOC.url
    # Round 2 issued field-targeted queries for the still-missing required field.
    assert any("rent" in query for query in calls[1])


def test_honest_n_of_m_coverage_never_pads():
    good_docs = [
        FetchedDoc(
            url=f"https://realsite.example/g{i}",
            text=f"{i} Main St.\nRent is $2,10{i} per month.\nPosted 2026-06-01.",
            fetched_at="2026-06-09T00:00:00Z",
        )
        for i in range(3)
    ]
    thin_docs = [
        FetchedDoc(
            url=f"https://portal.example/t{i}",
            text="Landing page, no unit details, contact us.",
            fetched_at="2026-06-09T00:00:00Z",
        )
        for i in range(4)
    ]
    all_docs = {doc.url: doc for doc in good_docs + thin_docs}

    class PerDocLLM:
        def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
            if "research planning assistant" in system:
                return LLMResult(
                    content=json.dumps(
                        {"entity": "rental listing", "fields": [{"name": "rent", "required": True}]}
                    ),
                    model_used="fake-model",
                )
            if "extract structured fields" in system:
                for i in range(3):
                    if f"realsite.example/g{i}" in prompt:
                        return LLMResult(
                            content=json.dumps(
                                {"records": [{"rent": {"value": f"$2,10{i}/month", "quote": f"Rent is $2,10{i} per month"}}]}
                            ),
                            model_used="fake-model",
                        )
            return LLMResult(content=json.dumps({"records": []}), model_used="fake-model")

    report = run_research(
        "rental listing",
        search_fn=lambda _q: list(all_docs),
        fetch_fn=lambda urls: [all_docs[u] for u in urls if u in all_docs],
        llm=PerDocLLM(),
        settings=Settings(model_mode="live", research_max_results=5, research_cove_enabled=False),
        now=NOW,
    )
    # Target was 5; exactly the 3 real ones verify and the 4 thin pages are listed honestly.
    assert len(report.verified) == 3
    assert len(report.could_not_verify) == 4
    assert any("verified 3 of a target 5" in note for note in report.coverage_notes)


# --- P11: dry-run and executor-failure ledger paths -----------------------------------


def _settings(tmp_path) -> Settings:
    return Settings(
        audit_dir=tmp_path / "audit",
        action_dir=tmp_path / "actions",
        memory_dir=tmp_path / "memory",
        research_progress_dir=tmp_path / "research",
    )


def test_research_run_dry_run_executes_nothing(tmp_path):
    client = TestClient(create_app(_settings(tmp_path)))
    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "research_run",
            "target": "verified rentals",
            "description": "x",
            "risk": "low",
        },
    ).json()
    result = client.post(
        f"/v1/actions/{action['action_id']}/execute",
        json={"actor": "org_control", "dry_run": True},
    ).json()
    assert result["output"]["dry_run"] is True
    assert result["output"]["executor"] == "grounded_research"
    assert result["action"]["status"] != "failed"


def test_research_run_executor_failure_marks_action_failed(tmp_path, monkeypatch):
    def broken_build(settings, **kwargs):
        raise RuntimeError("acquisition exploded with secret token=abc123shhh")

    monkeypatch.setattr("org_control.actions.build_web_acquisition", broken_build)
    client = TestClient(create_app(_settings(tmp_path)))
    action = client.post(
        "/v1/actions/propose",
        json={
            "action_type": "research_run",
            "target": "verified rentals",
            "description": "x",
            "risk": "low",
        },
    ).json()
    result = client.post(
        f"/v1/actions/{action['action_id']}/execute",
        json={"actor": "org_control"},
    ).json()
    assert result["action"]["status"] == "failed"
    assert "error" in result["output"]
    # The failure reason is redacted before it reaches the ledger.
    assert "abc123shhh" not in json.dumps(result)
