"""The Planner: turn a ResearchSpec into a bounded set of acquisition sub-queries.

Deterministic and model-free. It decomposes the objective across the spec's locations and
source allowlist into concrete search queries the acquisition stage runs (one fan-out per
query). Mirrors the planner stage of GPT-Researcher/STORM but stays small and testable: no
model call, a hard cap on query count, and stable ordering.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from org_control.config import Settings
from org_control.research.models import clamp_text
from org_control.research.spec import ResearchSpec


class SubQuery(BaseModel):
    query: str
    purpose: str = "discover"
    location: str = ""
    target_fields: list[str] = Field(default_factory=list)

    @field_validator("query")
    @classmethod
    def _bound_query(cls, value: str) -> str:
        return clamp_text(value, 300)


class ResearchPlan(BaseModel):
    objective: str
    subqueries: list[SubQuery] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def build_plan(spec: ResearchSpec, *, settings: Settings | None = None) -> ResearchPlan:
    settings = settings or Settings()
    cap = max(1, settings.research_max_subqueries)
    base = (spec.entity or "").strip()
    objective_terms = base or spec.objective[:60]
    locations = [loc for loc in spec.locations if loc.strip()] or [""]
    required = spec.required_fields()

    subqueries: list[SubQuery] = []
    seen: set[str] = set()

    def _add(query: str, *, purpose: str, location: str) -> None:
        text = " ".join(query.split())
        key = text.lower()
        if not text or key in seen:
            return
        seen.add(key)
        subqueries.append(
            SubQuery(query=text, purpose=purpose, location=location, target_fields=required)
        )

    for location in locations:
        discover = f"{objective_terms} {location}".strip()
        _add(discover, purpose="discover", location=location)
        for source in spec.source_allowlist[:3]:
            _add(f"{discover} {source}".strip(), purpose="source", location=location)
        if len(subqueries) >= cap:
            break

    notes: list[str] = []
    if len(subqueries) >= cap:
        notes.append(f"query plan truncated to the {cap}-query cap; widen research_max_subqueries to cover more")
    if not spec.locations:
        notes.append("no locations in spec; planned a single broad discovery sweep")

    return ResearchPlan(objective=spec.objective, subqueries=subqueries[:cap], notes=notes)
