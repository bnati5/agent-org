from __future__ import annotations

import json

from org_control.config import Settings
from org_control.llm import LLMResult
from org_control.research import FetchedDoc, ResearchSpec, propose_record
from org_control.research.extract import _extraction_schema, _response_format
from org_control.research.spec import FieldSpec

DOC = FetchedDoc(
    url="https://site.example/1",
    text="456 Bright Ave. Rent is $2,550 per month. Gym details vary.",
    fetched_at="2026-06-09T00:00:00Z",
)


def _spec() -> ResearchSpec:
    return ResearchSpec(
        objective="find rental",
        entity="rental listing",
        fields=[
            FieldSpec(name="address", required=True),
            FieldSpec(name="rent", required=True),
            FieldSpec(name="gym", required=False),
        ],
    )


class SequenceLLM:
    """Returns a sequence of contents across calls and records each response_format."""

    def __init__(self, contents: list[str]):
        self.contents = contents
        self.calls: list = []
        self._i = 0

    def complete(self, *, system, prompt, model=None, response_format=None) -> LLMResult:
        self.calls.append(response_format)
        content = self.contents[min(self._i, len(self.contents) - 1)]
        self._i += 1
        return LLMResult(content=content, model_used="fake-model")


# --- schema-constrained decoding ---------------------------------------------------


def test_extraction_schema_constrains_record_arrays_with_a_property_per_field():
    schema = _extraction_schema(_spec())
    assert schema["type"] == "json_schema"
    records = schema["json_schema"]["schema"]["properties"]["records"]
    assert records["type"] == "array"
    props = records["items"]["properties"]
    assert set(props) == {"address", "rent", "gym"}
    assert props["address"]["required"] == ["value", "quote"]


def test_response_format_toggles_between_schema_and_json_object():
    spec = _spec()
    assert _response_format(spec, Settings(research_schema_constrained=True))["type"] == "json_schema"
    assert _response_format(spec, Settings(research_schema_constrained=False)) == {"type": "json_object"}
    # No fields means no schema to constrain to.
    empty = ResearchSpec(objective="x", fields=[])
    assert _response_format(empty, Settings(research_schema_constrained=True)) == {"type": "json_object"}


def test_propose_record_passes_the_json_schema_to_the_model():
    llm = SequenceLLM([json.dumps({"address": {"value": "456 Bright Ave", "quote": "456 Bright Ave"}})])
    propose_record(DOC, _spec(), llm=llm, settings=Settings(model_mode="live"))
    assert llm.calls and llm.calls[0]["type"] == "json_schema"


# --- self-consistency voting -------------------------------------------------------


def _sample(gym_value: str) -> str:
    return json.dumps(
        {
            "address": {"value": "456 Bright Ave", "quote": "456 Bright Ave"},
            "rent": {"value": "$2,550/mo", "quote": "Rent is $2,550 per month"},
            "gym": {"value": gym_value, "quote": "gym"},
        }
    )


def test_self_consistency_keeps_agreed_fields_and_drops_unstable_ones():
    # address and rent are stable across 3 samples; gym differs every time.
    llm = SequenceLLM([_sample("Excellent"), _sample("Basic"), _sample("Poor")])
    record = propose_record(
        DOC, _spec(), llm=llm, settings=Settings(model_mode="live", research_extract_samples=3)
    )
    fields = record.field_map()
    assert fields["address"].support == "quoted"
    assert fields["rent"].support == "quoted"
    # Unstable across samples -> treated as unsupported before the guard even runs.
    assert fields["gym"].support == "unknown"
    assert fields["gym"].value == "Unknown"
    assert len(llm.calls) == 3  # actually sampled k times


def test_single_sample_is_a_passthrough():
    llm = SequenceLLM([_sample("Excellent")])
    record = propose_record(
        DOC, _spec(), llm=llm, settings=Settings(model_mode="live", research_extract_samples=1)
    )
    assert record.field_map()["gym"].value == "Excellent"
    assert len(llm.calls) == 1


def _sample_omit(fields: dict) -> str:
    return json.dumps({k: {"value": v, "quote": q} for k, (v, q) in fields.items()})


def test_omitted_field_seen_once_is_recovered():
    """Recall fix: a field with one consistent value, omitted in other samples, is kept."""

    rent_q = "Rent is $2,650 per month"
    llm = SequenceLLM([
        _sample_omit({"rent": ("$2,650", rent_q), "ac": ("Yes", "central air conditioning")}),
        _sample_omit({"rent": ("$2,650", rent_q)}),  # ac omitted
        _sample_omit({"rent": ("$2,650", rent_q)}),  # ac omitted
    ])
    spec = ResearchSpec(
        objective="x", entity="rental",
        fields=[FieldSpec(name="rent"), FieldSpec(name="ac")],
    )
    doc = FetchedDoc(
        url="https://s.example/1",
        text="Rent is $2,650 per month. Central air conditioning included.",
        fetched_at="2026-06-09T00:00:00Z",
    )
    record = propose_record(doc, spec, llm=llm, settings=Settings(model_mode="live", research_extract_samples=3))
    fields = record.field_map()
    # ac appeared in only one sample but with one consistent value: recovered, not dropped.
    assert fields["ac"].value == "Yes"
    assert fields["rent"].value == "$2,650"
