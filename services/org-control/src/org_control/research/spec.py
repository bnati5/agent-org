"""The Spec Compiler: the self-prompting stage.

This is the "let the system prompt itself to be the best for the task" capability. It
turns a raw natural-language request into a typed :class:`ResearchSpec`: the entity being
researched, the field schema each result must fill (with which fields are required), the
hard constraints and weighted preferences, a price/budget range, the freshness window, the
source allow/block lists, and a generated, task-specific system prompt.

Two layers, both bounded:

- A deterministic baseline is always computed with no model: budget numbers, freshness,
  result count, and a generic field schema parsed straight from the text. Numbers are
  parsed in code, never trusted to a model, so the budget can never drift.
- When a live model is available it enriches the baseline (domain field schema, locations,
  scoring rubric, preferences). Malformed or stub output falls back to the baseline.

The generated ``task_system_prompt`` always embeds the grounding contract (no fabrication,
Unknown by rule, cite the fetched URL plus a verbatim quote, freshness, honest coverage),
so the self-written prompt is tied to the same invariant the grounding guard enforces.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, field_validator

from org_control.config import Settings
from org_control.llm import LLMClient
from org_control.research.models import clamp_text

_AMOUNT = re.compile(r"\$?\s?(\d{1,3}(?:,\d{3})+|\d{3,})(?:\.\d+)?")
_RANGE = re.compile(r"\$?\s?([\d,]{3,})\s*(?:to|through|-|and)\s*\$?\s?([\d,]{3,})", re.IGNORECASE)
_MAX = re.compile(
    r"(?:max(?:imum)?|up to|no more than|not?\s+above|above|over|stretch)[^.\n$]{0,30}\$?\s?([\d,]{3,})",
    re.IGNORECASE,
)
_RESULT_COUNT = re.compile(
    r"(?:top\s+(\d{1,2}))|(?:(\d{1,2})\s+(?:excellent|verified|great|solid|real|best))",
    re.IGNORECASE,
)

GROUNDING_CONTRACT = (
    "Grounding rules you must obey: "
    "1) Only state facts that appear verbatim in fetched source text. "
    "2) Every result must include the exact source URL that was fetched and a short verbatim "
    "quote for each non-obvious field. "
    "3) If the source does not state a field, write 'Unknown'. Never invent an address, price, "
    "link, transit time, or amenity. "
    "4) Prefer sources inside the freshness window and label anything older as stale. "
    "5) Return only what you verified. If you found three real options, return three plus an "
    "explicit 'could not verify' list. Do not pad to a target count and do not simulate data."
)


class FieldSpec(BaseModel):
    name: str
    description: str = ""
    required: bool = False
    unknown_ok: bool = True

    @field_validator("name")
    @classmethod
    def _bound_name(cls, value: str) -> str:
        return clamp_text(value, 80)

    @field_validator("description")
    @classmethod
    def _bound_desc(cls, value: str) -> str:
        return clamp_text(value, 240)


class WeightedDimension(BaseModel):
    name: str
    weight: float = 0.0
    description: str = ""

    @field_validator("name")
    @classmethod
    def _bound_name(cls, value: str) -> str:
        return clamp_text(value, 80)

    @field_validator("weight")
    @classmethod
    def _bound_weight(cls, value: float) -> float:
        return max(0.0, min(float(value), 1.0))


class BudgetRange(BaseModel):
    currency: str = ""
    ideal_min: float | None = None
    ideal_max: float | None = None
    hard_max: float | None = None
    period: str = "month"


class ResearchSpec(BaseModel):
    objective: str
    entity: str = "result"
    locations: list[str] = Field(default_factory=list)
    fields: list[FieldSpec] = Field(default_factory=list)
    hard_constraints: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    scoring_rubric: list[WeightedDimension] = Field(default_factory=list)
    budget: BudgetRange | None = None
    freshness_max_age_days: int = 30
    source_allowlist: list[str] = Field(default_factory=list)
    source_blocklist: list[str] = Field(default_factory=list)
    max_results: int = 5
    task_system_prompt: str = ""

    @field_validator("objective", "entity")
    @classmethod
    def _bound(cls, value: str) -> str:
        return clamp_text(value, 400)

    def required_fields(self) -> list[str]:
        return [field.name for field in self.fields if field.required]


def _to_amount(raw: str) -> float | None:
    digits = raw.replace(",", "").strip()
    if not digits.isdigit():
        return None
    return float(digits)


_YEAR_LIKE = re.compile(r"^(19|20)\d{2}$")
_BUDGET_CONTEXT = (
    "rent",
    "budget",
    "price",
    "cost",
    "pay",
    "fee",
    "month",
    "/mo",
    "per mo",
    "maximum",
    "max",
    "up to",
    "above",
    "stretch",
)


def _candidate_amounts(request: str) -> set[float]:
    """Amounts that plausibly denote money: a $ sign nearby or budget context, never a bare year.

    A bare 3-4 digit token (a year, a square footage, a street number) must not silently
    become a budget ceiling; that failure class is how the original incident inflated specs.
    """

    amounts: set[float] = set()
    for match in _AMOUNT.finditer(request):
        value = _to_amount(match.group(1))
        if value is None or value < 100:
            continue
        has_dollar = "$" in request[max(0, match.start() - 2) : match.start() + 1]
        if _YEAR_LIKE.match(match.group(1).replace(",", "")) and not has_dollar:
            continue
        window = request[max(0, match.start() - 40) : match.end() + 40].lower()
        if has_dollar or any(keyword in window for keyword in _BUDGET_CONTEXT):
            amounts.add(value)
    return amounts


def parse_budget(request: str) -> BudgetRange | None:
    """Parse budget numbers deterministically. Numbers are never left to a model."""

    amounts = _candidate_amounts(request)
    if not amounts:
        return None

    ideal_min = ideal_max = None
    range_match = _RANGE.search(request)
    if range_match:
        low = _to_amount(range_match.group(1))
        high = _to_amount(range_match.group(2))
        if low in amounts and high in amounts:
            ideal_min, ideal_max = sorted((low, high))

    hard_max = None
    max_match = _MAX.search(request)
    if max_match:
        candidate = _to_amount(max_match.group(1))
        if candidate in amounts:
            hard_max = candidate
    largest = max(amounts)
    hard_max = max(hard_max, largest) if hard_max is not None else largest

    currency = "$" if "$" in request else ""
    return BudgetRange(currency=currency, ideal_min=ideal_min, ideal_max=ideal_max, hard_max=hard_max)


def parse_max_results(request: str, default: int) -> int:
    match = _RESULT_COUNT.search(request)
    if not match:
        return default
    value = match.group(1) or match.group(2)
    try:
        count = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(count, 20))


def _render_task_prompt(spec: ResearchSpec) -> str:
    field_lines = ", ".join(
        f"{field.name}{' (required)' if field.required else ''}" for field in spec.fields
    )
    parts = [
        f"You are a verification-first research agent. Objective: {spec.objective}",
        f"You are finding: {spec.entity}.",
    ]
    if spec.locations:
        parts.append("Focus areas: " + ", ".join(spec.locations) + ".")
    if field_lines:
        parts.append("For each result, fill these fields: " + field_lines + ".")
    if spec.hard_constraints:
        parts.append("Hard constraints (reject anything that fails these): " + "; ".join(spec.hard_constraints) + ".")
    if spec.budget and (spec.budget.ideal_max or spec.budget.hard_max):
        budget = spec.budget
        bounds = []
        if budget.ideal_min or budget.ideal_max:
            bounds.append(f"ideal {budget.currency}{budget.ideal_min:g}-{budget.currency}{budget.ideal_max:g}" if budget.ideal_min and budget.ideal_max else "")
        if budget.hard_max:
            bounds.append(f"never above {budget.currency}{budget.hard_max:g}")
        parts.append("Budget per " + budget.period + ": " + ", ".join(b for b in bounds if b) + ".")
    parts.append(f"Only present sources fetched within {spec.freshness_max_age_days} days where freshness matters.")
    parts.append(GROUNDING_CONTRACT)
    return clamp_text(" ".join(parts), 4_000)


def _baseline_spec(request: str, settings: Settings) -> ResearchSpec:
    spec = ResearchSpec(
        objective=request,
        entity="result",
        fields=[
            FieldSpec(name="title", description="Short label for the result", required=True),
            FieldSpec(name="summary", description="What this result is, in one line"),
        ],
        scoring_rubric=[WeightedDimension(name="relevance", weight=1.0, description="Fit to the objective")],
        budget=parse_budget(request),
        freshness_max_age_days=settings.research_freshness_days,
        max_results=parse_max_results(request, settings.research_max_results),
    )
    return spec.model_copy(update={"task_system_prompt": _render_task_prompt(spec)})


# Process/meta fields a source page can never state. Observed live 2026-06-10: enrichment
# marked "verification_status" required, making verification impossible by construction.
_META_FIELD_TOKENS = {
    "verification",
    "verified",
    "status",
    "score",
    "rank",
    "ranking",
    "recommendation",
    "source",
    "link",
    "url",
    "confidence",
}


def _is_meta_field(name: str) -> bool:
    tokens = set(re.split(r"[\s_\-]+", name.casefold()))
    return bool(tokens & _META_FIELD_TOKENS)


def _coerce_fields(raw: object) -> list[FieldSpec]:
    fields: list[FieldSpec] = []
    if not isinstance(raw, list):
        return fields
    for item in raw[:40]:
        if isinstance(item, str):
            if not _is_meta_field(item):
                fields.append(FieldSpec(name=item))
        elif isinstance(item, dict) and item.get("name"):
            name = str(item.get("name"))
            if _is_meta_field(name):
                continue
            fields.append(
                FieldSpec(
                    name=name,
                    description=str(item.get("description", "")),
                    required=bool(item.get("required", False)),
                    unknown_ok=bool(item.get("unknown_ok", True)),
                )
            )
    return fields


def _coerce_rubric(raw: object) -> list[WeightedDimension]:
    rubric: list[WeightedDimension] = []
    if not isinstance(raw, list):
        return rubric
    for item in raw[:20]:
        if isinstance(item, dict) and item.get("name"):
            rubric.append(
                WeightedDimension(
                    name=str(item.get("name")),
                    weight=float(item.get("weight", 0.0) or 0.0),
                    description=str(item.get("description", "")),
                )
            )
    return rubric


def _coerce_str_list(raw: object, limit: int) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [clamp_text(item, 200) for item in raw[:limit] if str(item).strip()]


def _extract_json(text: str) -> dict | None:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


_ENRICH_SYSTEM = (
    "You are a research planning assistant. Given a user's research request, return ONLY a "
    "JSON object describing how to research it. Keys: entity (string), locations (string array), "
    "fields (array of {name, description, required, unknown_ok}), hard_constraints (string array), "
    "preferences (string array), scoring_rubric (array of {name, weight, description} with weights "
    "summing to ~1.0), source_allowlist (string array of site names), source_blocklist (string array). "
    "Always copy every named city, neighborhood, intersection, or area from the request into "
    "locations. Do not include prose. Do not invent budget numbers."
)


_ENRICH_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "research_spec_enrichment",
        "schema": {
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "locations": {"type": "array", "items": {"type": "string"}, "maxItems": 30},
                "fields": {
                    "type": "array",
                    "maxItems": 40,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                            "required": {"type": "boolean"},
                            "unknown_ok": {"type": "boolean"},
                        },
                        "required": ["name"],
                        "additionalProperties": False,
                    },
                },
                "hard_constraints": {"type": "array", "items": {"type": "string"}, "maxItems": 40},
                "preferences": {"type": "array", "items": {"type": "string"}, "maxItems": 40},
                "scoring_rubric": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "weight": {"type": "number"},
                            "description": {"type": "string"},
                        },
                        "required": ["name"],
                        "additionalProperties": False,
                    },
                },
                "source_allowlist": {"type": "array", "items": {"type": "string"}, "maxItems": 30},
                "source_blocklist": {"type": "array", "items": {"type": "string"}, "maxItems": 30},
            },
            "required": ["entity", "fields"],
            "additionalProperties": False,
        },
    },
}


def _try_llm_enrichment(request: str, llm: LLMClient, settings: Settings) -> dict | None:
    if settings.model_mode == "stub":
        return None
    response_format = _ENRICH_SCHEMA if settings.research_schema_constrained else {"type": "json_object"}
    try:
        # The resident workhorse handles enrichment too: a single research run must never
        # force a model swap on the 8 GB card (docs/model-strategy.md no-thrash rule).
        result = llm.complete(
            system=_ENRICH_SYSTEM,
            prompt=request,
            model=settings.default_model,
            response_format=response_format,
        )
    except Exception:
        return None
    if result.model_used.startswith("stub/"):
        return None
    return _extract_json(result.content)


def compile_spec(request: str, *, llm: LLMClient | None = None, settings: Settings | None = None) -> ResearchSpec:
    """Compile a raw request into a typed, grounded :class:`ResearchSpec`.

    Always returns a valid spec. The deterministic baseline holds whenever no model is
    available or the model output cannot be parsed, so this is safe in stub/offline mode.
    """

    settings = settings or Settings()
    cleaned = clamp_text(request, 8_000)
    baseline = _baseline_spec(cleaned, settings)
    if llm is None:
        return baseline

    enrichment = _try_llm_enrichment(cleaned, llm, settings)
    if not enrichment:
        return baseline

    fields = _coerce_fields(enrichment.get("fields")) or baseline.fields
    rubric = _coerce_rubric(enrichment.get("scoring_rubric")) or baseline.scoring_rubric
    merged = baseline.model_copy(
        update={
            "entity": clamp_text(enrichment.get("entity") or baseline.entity, 200),
            "locations": _coerce_str_list(enrichment.get("locations"), 30),
            "fields": fields,
            "hard_constraints": _coerce_str_list(enrichment.get("hard_constraints"), 40),
            "preferences": _coerce_str_list(enrichment.get("preferences"), 40),
            "scoring_rubric": rubric,
            "source_allowlist": _coerce_str_list(enrichment.get("source_allowlist"), 30),
            "source_blocklist": _coerce_str_list(enrichment.get("source_blocklist"), 30),
            # Budget stays deterministic: the model is never trusted with the numbers.
            "budget": baseline.budget,
        }
    )
    return merged.model_copy(update={"task_system_prompt": _render_task_prompt(merged)})
