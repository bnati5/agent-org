from __future__ import annotations

import json

from org_control.config import Settings
from org_control.llm import LLMClient, LLMResult
from org_control.research import (
    ResearchSpec,
    build_plan,
    compile_spec,
    parse_budget,
    parse_max_results,
)
from org_control.research.spec import GROUNDING_CONTRACT

RENTAL_REQUEST = (
    "I need a 2 bedroom rental in Toronto. "
    "Ideal rent: $2,400 to $2,600/month. "
    "Maximum rent: $2,700 to $2,800/month only if the place is excellent. "
    "Do not show listings above $2,800. Must have air conditioning and be near the subway. "
    "I would rather see 3 excellent verified options than 15 lazy matches."
)


class FakeLLM:
    """Stand-in for LLMClient that returns canned content without a real model."""

    def __init__(self, content: str, model_used: str = "fake-reason-model"):
        self._content = content
        self._model_used = model_used

    def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
        return LLMResult(content=self._content, model_used=self._model_used)


# --- deterministic parsing ---------------------------------------------------------


def test_parse_budget_extracts_ideal_range_and_hard_max():
    budget = parse_budget(RENTAL_REQUEST)
    assert budget is not None
    assert budget.ideal_min == 2400
    assert budget.ideal_max == 2600
    assert budget.hard_max == 2800
    assert budget.currency == "$"


def test_parse_budget_handles_no_amounts():
    assert parse_budget("find me a calm neighborhood") is None


def test_parse_max_results_reads_explicit_count():
    assert parse_max_results(RENTAL_REQUEST, default=5) == 3
    assert parse_max_results("show me the top 8 options", default=5) == 8
    assert parse_max_results("just look around", default=5) == 5


# --- compile_spec: stub-safe baseline ----------------------------------------------


def test_compile_spec_without_model_returns_valid_grounded_baseline():
    spec = compile_spec(RENTAL_REQUEST, llm=None, settings=Settings())
    assert isinstance(spec, ResearchSpec)
    assert spec.max_results == 3
    assert spec.budget and spec.budget.hard_max == 2800
    assert spec.required_fields()  # at least one required field
    # The self-written prompt always carries the grounding contract.
    assert "Never invent" in spec.task_system_prompt
    assert GROUNDING_CONTRACT[:30] in spec.task_system_prompt


def test_compile_spec_with_stub_client_falls_back_to_baseline():
    # A real client in stub mode cannot produce JSON; compiler must not crash or enrich.
    spec = compile_spec(RENTAL_REQUEST, llm=LLMClient(Settings()), settings=Settings())
    assert spec.entity == "result"  # baseline entity, no enrichment
    assert spec.budget and spec.budget.ideal_min == 2400


# --- compile_spec: model enrichment ------------------------------------------------


ENRICHMENT_JSON = json.dumps(
    {
        "entity": "rental listing",
        "locations": ["St. Clair West", "Davisville"],
        "fields": [
            {"name": "address", "required": True},
            {"name": "rent", "required": True},
            {"name": "gym", "required": False},
        ],
        "hard_constraints": ["air conditioning", "near subway"],
        "preferences": ["rent-controlled", "balcony"],
        "scoring_rubric": [
            {"name": "safety", "weight": 0.25},
            {"name": "ttc", "weight": 0.2},
        ],
        "source_allowlist": ["realtor.ca", "condos.ca"],
        "source_blocklist": ["travelocity"],
    }
)


def test_compile_spec_enriches_from_model_but_keeps_deterministic_budget():
    live = Settings(model_mode="live")
    spec = compile_spec(RENTAL_REQUEST, llm=FakeLLM(ENRICHMENT_JSON), settings=live)
    assert spec.entity == "rental listing"
    assert "St. Clair West" in spec.locations
    assert set(spec.required_fields()) >= {"address", "rent"}
    assert "realtor.ca" in spec.source_allowlist
    # Budget numbers come from deterministic parsing, never from the model.
    assert spec.budget and spec.budget.ideal_min == 2400 and spec.budget.hard_max == 2800
    # Regenerated prompt reflects enriched locations and still carries grounding rules.
    assert "St. Clair West" in spec.task_system_prompt
    assert "Never invent" in spec.task_system_prompt


def test_compile_spec_falls_back_when_model_returns_non_json():
    live = Settings(model_mode="live")
    spec = compile_spec(RENTAL_REQUEST, llm=FakeLLM("Sorry, I cannot do that."), settings=live)
    assert spec.entity == "result"
    assert spec.budget and spec.budget.ideal_min == 2400


# --- planner -----------------------------------------------------------------------


def _enriched_spec() -> ResearchSpec:
    return compile_spec(RENTAL_REQUEST, llm=FakeLLM(ENRICHMENT_JSON), settings=Settings(model_mode="live"))


def test_plan_covers_each_location_with_entity_terms():
    plan = build_plan(_enriched_spec(), settings=Settings())
    discover = [sq for sq in plan.subqueries if sq.purpose == "discover"]
    locations = {sq.location for sq in discover}
    assert {"St. Clair West", "Davisville"} <= locations
    assert all("rental listing" in sq.query for sq in discover)


def test_plan_adds_source_targeted_queries():
    plan = build_plan(_enriched_spec(), settings=Settings())
    source_queries = [sq for sq in plan.subqueries if sq.purpose == "source"]
    assert any("realtor.ca" in sq.query for sq in source_queries)


def test_plan_carries_required_fields_as_targets():
    plan = build_plan(_enriched_spec(), settings=Settings())
    assert all(set(sq.target_fields) >= {"address", "rent"} for sq in plan.subqueries)


def test_plan_is_bounded_and_notes_truncation():
    plan = build_plan(_enriched_spec(), settings=Settings(research_max_subqueries=2))
    assert len(plan.subqueries) == 2
    assert any("truncated" in note for note in plan.notes)


def test_plan_without_locations_does_one_broad_sweep():
    spec = compile_spec(RENTAL_REQUEST, llm=None, settings=Settings())  # baseline, no locations
    plan = build_plan(spec, settings=Settings())
    assert len(plan.subqueries) == 1
    assert any("broad discovery" in note for note in plan.notes)
