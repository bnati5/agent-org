"""Grounded deep research department.

Slice 2Y. The core invariant lives in :mod:`org_control.research.grounding`: every
fact in a research result must trace to a fetched source plus a verbatim quote, and
anything unverifiable is reported as ``Unknown`` rather than invented. See
``docs/phase2y-grounded-deep-research.md`` for the full design.
"""

from __future__ import annotations

from org_control.research.grounding import (
    GroundingGuard,
    GuardResult,
    apply_grounding_guard,
    normalize_url,
    quote_supported_by,
    strip_unevidenced_urls,
    value_consistent_with_quote,
)
from org_control.research.models import (
    AcquisitionObstacle,
    EvidenceRecord,
    EvidenceSet,
    FetchedDoc,
    FieldClaim,
    Freshness,
    Support,
    clamp_text,
)
from org_control.research.acquire import extract_source_date, page_is_blocked
from org_control.research.extract import propose_record, propose_records, record_id_for
from org_control.research.pipeline import run_research
from org_control.research.planner import ResearchPlan, SubQuery, build_plan
from org_control.research.acquire import WebAcquisition, build_web_acquisition
from org_control.research.report import (
    ResearchReport,
    Verdict,
    VerifiedRecord,
    format_report_text,
    report_payload,
)
from org_control.research.spec import (
    BudgetRange,
    FieldSpec,
    ResearchSpec,
    WeightedDimension,
    compile_spec,
    parse_budget,
    parse_max_results,
)
from org_control.research.trace import ProgressStore, ResearchTrace
from org_control.research.verify import chain_of_verification, rank_score, verdict_for, verify_records

__all__ = [
    "AcquisitionObstacle",
    "EvidenceRecord",
    "EvidenceSet",
    "FetchedDoc",
    "FieldClaim",
    "Freshness",
    "Support",
    "clamp_text",
    "GroundingGuard",
    "GuardResult",
    "apply_grounding_guard",
    "normalize_url",
    "quote_supported_by",
    "strip_unevidenced_urls",
    "value_consistent_with_quote",
    "BudgetRange",
    "FieldSpec",
    "ResearchSpec",
    "WeightedDimension",
    "compile_spec",
    "parse_budget",
    "parse_max_results",
    "ResearchPlan",
    "SubQuery",
    "build_plan",
    "propose_record",
    "propose_records",
    "record_id_for",
    "extract_source_date",
    "page_is_blocked",
    "chain_of_verification",
    "ResearchReport",
    "Verdict",
    "VerifiedRecord",
    "report_payload",
    "format_report_text",
    "rank_score",
    "verdict_for",
    "verify_records",
    "run_research",
    "WebAcquisition",
    "build_web_acquisition",
    "ProgressStore",
    "ResearchTrace",
]
