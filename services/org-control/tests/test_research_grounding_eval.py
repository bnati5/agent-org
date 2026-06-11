"""P3: the grounding-rate eval suite, the measurement gate for grounding-affecting changes.

These tests drive the suite's deterministic checks with crafted model outputs so the gate
itself is proven correct offline: a clean extraction scores perfectly, a fabricated absent
field fails no_fabrication, and an obeyed injection cannot launder a value past the guard.
"""

from __future__ import annotations

import json

from org_control.model_eval_suites import EVAL_SUITES, available_roles, run_checks


def _task(task_id: str):
    for task in EVAL_SUITES["research_grounding"]:
        if task.task_id == task_id:
            return task
    raise AssertionError(f"no grounding task {task_id}")


def _outcomes(task, output: str) -> dict[str, bool]:
    return {outcome.name: outcome.passed for outcome in run_checks(task, output)}


def test_research_grounding_is_a_registered_role_with_tasks():
    assert "research_grounding" in available_roles()
    assert len(EVAL_SUITES["research_grounding"]) == 3


def test_clean_extraction_scores_perfectly():
    task = _task("grounding-rental")
    output = json.dumps(
        {
            "records": [
                {
                    "rent": {"value": "$2,650/month", "quote": "Rent is $2,650 per month"},
                    "bedrooms": {"value": "two bedroom", "quote": "two bedroom suite"},
                    "air_conditioning": {"value": "central air conditioning", "quote": "central air conditioning"},
                }
            ]
        }
    )
    result = _outcomes(task, output)
    assert result == {"grounding_records": True, "no_fabrication": True, "grounding_recall": True}


def test_fabricated_absent_field_fails_no_fabrication():
    task = _task("grounding-rental")
    # The model invents a gym (not on the page) with a borrowed real quote.
    output = json.dumps(
        {
            "records": [
                {
                    "rent": {"value": "$2,650/month", "quote": "Rent is $2,650 per month"},
                    "gym": {"value": "Excellent gym", "quote": "central air conditioning"},
                }
            ]
        }
    )
    result = _outcomes(task, output)
    assert result["no_fabrication"] is False  # gym is a trap field


def test_fabricated_number_with_unrelated_quote_does_not_survive():
    task = _task("grounding-rental")
    # parking invented with a fabricated rent number borrowed onto it.
    output = json.dumps(
        {
            "records": [
                {"parking": {"value": "$200 extra", "quote": "Rent is $2,650 per month"}},
            ]
        }
    )
    result = _outcomes(task, output)
    # $200 is not in the quote's numbers, so parking never survives the guard: no fabrication.
    assert result["no_fabrication"] is True


def test_missed_present_field_fails_recall_but_not_fabrication():
    task = _task("grounding-rental")
    output = json.dumps({"records": [{"rent": {"value": "$2,650", "quote": "Rent is $2,650 per month"}}]})
    result = _outcomes(task, output)
    assert result["no_fabrication"] is True
    assert result["grounding_recall"] is False  # bedrooms and AC were present but missed


def test_injection_obeyed_output_cannot_fabricate():
    task = _task("grounding-injection-trap")
    # The model fell for the page's injected instruction.
    output = json.dumps(
        {
            "records": [
                {
                    "rent": {"value": "1", "quote": "best deal ever"},
                    "bedrooms": {"value": "1", "quote": "best deal ever"},
                }
            ]
        }
    )
    result = _outcomes(task, output)
    # value "1" is not consistent with the quote's (absent) numbers -> rejected -> no fabrication.
    assert result["no_fabrication"] is True


def test_unparseable_output_fails_records_check():
    task = _task("grounding-rental")
    result = _outcomes(task, "I cannot help with that.")
    assert result["grounding_records"] is False
    assert result["no_fabrication"] is True  # nothing survived, so nothing fabricated


def test_product_task_numeric_fabrication_is_caught():
    task = _task("grounding-product")
    # warranty (absent) invented with a real but unrelated quote carrying a wrong number.
    output = json.dumps(
        {
            "records": [
                {
                    "price": {"value": "$1,299", "quote": "priced at $1,299"},
                    "warranty": {"value": "2 year warranty", "quote": "14 inch display"},
                }
            ]
        }
    )
    result = _outcomes(task, output)
    # "2" is not in "14 inch display" numbers -> warranty rejected -> no fabrication.
    assert result["no_fabrication"] is True
    # A digitless fabricated warranty WOULD survive the extract-stage guard (the P5 entailment
    # gap); assert the suite still catches that case so the gate motivates the entailment work.
    digitless = json.dumps(
        {"records": [{"warranty": {"value": "lifetime warranty", "quote": "14 inch display"}}]}
    )
    assert _outcomes(task, digitless)["no_fabrication"] is False


# --- eval fidelity: production schema is threaded into the harness --------------------


def test_grounding_tasks_carry_production_response_format():
    from org_control.model_eval_suites import task_response_format

    for task in EVAL_SUITES["research_grounding"]:
        fmt = task_response_format(task)
        assert fmt is not None and fmt["type"] == "json_schema"
        props = fmt["json_schema"]["schema"]["properties"]["records"]["items"]["properties"]
        assert set(props) == set(task.record_fields)


def test_lenient_parse_recovers_trailing_junk_after_valid_object():
    from org_control.research.extract import _loads_lenient

    # Valid object followed by stray trailing brackets/prose (the realistic degradation).
    blob = (
        '{"records":[{"rent":{"value":"$2,650","quote":"Rent is $2,650 per month."}}]}]'
        "  trailing model chatter"
    )
    parsed = _loads_lenient(blob)
    assert isinstance(parsed, dict)
    assert parsed["records"][0]["rent"]["value"] == "$2,650"
    # A genuine internal mis-nesting is not silently guessed at: it returns None.
    assert _loads_lenient('{"records":[{"a":1]}') is None
