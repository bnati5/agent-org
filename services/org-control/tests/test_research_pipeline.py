from __future__ import annotations

import json
from datetime import UTC, datetime

from org_control.config import Settings
from org_control.llm import LLMResult
from org_control.research import (
    EvidenceRecord,
    FetchedDoc,
    FieldClaim,
    ResearchSpec,
    propose_record,
    rank_score,
    run_research,
    verdict_for,
    verify_records,
)
from org_control.research.spec import FieldSpec

NOW = datetime(2026, 6, 9, tzinfo=UTC)

GOOD_DOC = FetchedDoc(
    url="https://realsite.example/listing/456",
    text=(
        "456 Bright Ave, Toronto\n"
        "Rent is $2,550 per month. Central air conditioning throughout. "
        "In-suite laundry. Steps to the subway. Posted 2026-06-02."
    ),
    fetched_at="2026-06-09T00:00:00Z",
    source_date="2026-06-02",
)

THIN_DOC = FetchedDoc(
    url="https://portal.example/apartments",
    text="Generic apartments landing page. Contact us for current availability.",
    fetched_at="2026-06-09T00:00:00Z",
    source_date="2026-06-08",
)

# Quotes for address/rent exist verbatim in GOOD_DOC; the gym quote exists in neither doc,
# so the guard must downgrade the model's gym claim even though the model asserted it.
EXTRACTION_JSON = json.dumps(
    {
        "address": {"value": "456 Bright Ave", "quote": "456 Bright Ave, Toronto"},
        "rent": {"value": "$2,550/month", "quote": "Rent is $2,550 per month"},
        "gym": {"value": "Excellent gym with squat racks", "quote": "state of the art fitness center"},
    }
)

ENRICHMENT_JSON = json.dumps(
    {
        "entity": "rental listing",
        "locations": ["Davisville"],
        "fields": [
            {"name": "address", "required": True},
            {"name": "rent", "required": True},
            {"name": "gym", "required": False},
        ],
        "source_allowlist": ["realtor.ca"],
    }
)


class RoutingFakeLLM:
    """Returns enrichment JSON to the spec compiler and extraction JSON to the extractor."""

    def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
        if "research planning assistant" in system:
            content = ENRICHMENT_JSON
        elif "extract structured fields" in system:
            content = EXTRACTION_JSON
        else:
            content = "{}"
        return LLMResult(content=content, model_used="fake-model")


def _rental_spec() -> ResearchSpec:
    return ResearchSpec(
        objective="Find a verified rental",
        entity="rental listing",
        fields=[
            FieldSpec(name="address", required=True),
            FieldSpec(name="rent", required=True),
            FieldSpec(name="gym", required=False),
        ],
        max_results=1,
    )


# --- extraction + guard interaction ------------------------------------------------


def test_propose_record_is_all_unknown_without_a_model():
    record = propose_record(GOOD_DOC, _rental_spec(), llm=None, settings=Settings())
    assert record.primary_url == GOOD_DOC.url
    assert all(claim.support == "unknown" for claim in record.fields)


def test_propose_record_marks_model_claims_quoted_for_the_guard_to_check():
    record = propose_record(
        GOOD_DOC, _rental_spec(), llm=RoutingFakeLLM(), settings=Settings(model_mode="live")
    )
    fields = record.field_map()
    assert fields["address"].support == "quoted"
    assert fields["rent"].support == "quoted"
    # The extractor proposes gym as quoted; the guard (run later) will reject it.
    assert fields["gym"].support == "quoted"
    assert fields["gym"].quote == "state of the art fitness center"


# --- verdict logic -----------------------------------------------------------------


def test_verdict_rejected_when_no_quoted_support():
    record = EvidenceRecord(record_id="r", primary_url="https://x.example/a", support_score=0.0)
    verdict, notes = verdict_for(record, min_support=0.5)
    assert verdict == "rejected"
    assert notes


def test_verdict_needs_verification_when_required_missing():
    record = EvidenceRecord(
        record_id="r", primary_url="https://x.example/a", support_score=0.8, flags=["missing_required"]
    )
    verdict, _ = verdict_for(record, min_support=0.5)
    assert verdict == "needs_verification"


def test_verdict_verified_when_supported_and_complete():
    record = EvidenceRecord(
        record_id="r", primary_url="https://x.example/a", support_score=0.67, freshness="fresh"
    )
    verdict, _ = verdict_for(record, min_support=0.5)
    assert verdict == "verified"


def test_rank_score_prefers_fresh_complete_records():
    fresh = EvidenceRecord(record_id="a", support_score=0.8, freshness="fresh")
    stale_missing = EvidenceRecord(
        record_id="b", support_score=0.8, freshness="stale", flags=["missing_required"]
    )
    assert rank_score(fresh) > rank_score(stale_missing)


def test_verify_records_sorts_by_rank():
    low = EvidenceRecord(record_id="low", support_score=0.4)
    high = EvidenceRecord(record_id="high", support_score=0.9, freshness="fresh")
    ranked = verify_records([low, high], settings=Settings())
    assert [item.record.record_id for item in ranked] == ["high", "low"]


# --- end to end (offline) ----------------------------------------------------------


def _search_fn(_subqueries):
    return [GOOD_DOC.url, THIN_DOC.url]


def _fetch_fn(urls):
    by_url = {GOOD_DOC.url: GOOD_DOC, THIN_DOC.url: THIN_DOC}
    return [by_url[url] for url in urls if url in by_url]


def test_end_to_end_returns_only_grounded_results():
    report = run_research(
        "Find me a verified 2 bedroom rental near the subway with AC.",
        search_fn=_search_fn,
        fetch_fn=_fetch_fn,
        llm=RoutingFakeLLM(),
        settings=Settings(model_mode="live", research_max_results=1),
        now=NOW,
    )

    # Exactly the real listing is verified; the thin portal page cannot be.
    assert len(report.verified) == 1
    verified = report.verified[0]
    assert verified.record.primary_url == GOOD_DOC.url
    assert verified.verdict == "verified"

    fields = verified.record.field_map()
    assert fields["address"].value == "456 Bright Ave"
    assert fields["rent"].value == "$2,550/month"
    # The model claimed an excellent gym, but no source quote supports it: it is Unknown.
    assert fields["gym"].value == "Unknown"
    assert verified.record.freshness == "fresh"

    # The thin page is surfaced honestly as could-not-verify, never invented away.
    assert any(item.record.primary_url == THIN_DOC.url for item in report.could_not_verify)

    # Provenance is exactly what was fetched; nothing fabricated.
    assert set(report.provenance) == {GOOD_DOC.url, THIN_DOC.url}
    assert report.coverage_notes


def test_end_to_end_without_model_verifies_nothing_but_stays_honest():
    report = run_research(
        "Find me a rental.",
        search_fn=_search_fn,
        fetch_fn=_fetch_fn,
        llm=None,
        settings=Settings(research_max_results=1),
        now=NOW,
    )
    # No model means no extracted values, so nothing is falsely verified.
    assert report.verified == []
    assert report.provenance  # but it still fetched and reported honestly
    assert any("could not be verified" in note or "no result" in note for note in report.coverage_notes)
