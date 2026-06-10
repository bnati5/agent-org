"""Verified records and the final research report shape.

A :class:`VerifiedRecord` wraps a guarded :class:`EvidenceRecord` with a verdict and a
rank score. A :class:`ResearchReport` is what the department returns: only verified results
up front, an explicit could-not-verify list, the full provenance of fetched URLs, honest
coverage notes, the next search plan, and questions for the user. Nothing in here is ever
populated from un-guarded data.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from org_control.research.models import EvidenceRecord

Verdict = Literal["verified", "needs_verification", "rejected"]


class VerifiedRecord(BaseModel):
    record: EvidenceRecord
    verdict: Verdict = "needs_verification"
    rank_score: float = 0.0
    verification_notes: list[str] = Field(default_factory=list)


class ResearchReport(BaseModel):
    objective: str
    entity: str = "result"
    verified: list[VerifiedRecord] = Field(default_factory=list)
    could_not_verify: list[VerifiedRecord] = Field(default_factory=list)
    provenance: list[str] = Field(default_factory=list)
    coverage_notes: list[str] = Field(default_factory=list)
    next_search_plan: list[str] = Field(default_factory=list)
    questions_for_user: list[str] = Field(default_factory=list)
    rounds_run: int = 0


def _record_payload(item: VerifiedRecord, *, max_fields: int = 40, quote_max: int = 240) -> dict:
    record = item.record
    return {
        "title": record.title,
        "primary_url": record.primary_url,
        "verdict": item.verdict,
        "rank_score": item.rank_score,
        "support_score": record.support_score,
        "freshness": record.freshness,
        "flags": record.flags[:10],
        "fields": [
            {
                "field": claim.field,
                "value": claim.value,
                "support": claim.support,
                "quote": claim.quote[:quote_max],
                "source_url": claim.source_url,
                "source_date": claim.source_date,
            }
            for claim in record.fields[:max_fields]
        ],
        "verification_notes": item.verification_notes[:6],
    }


def report_payload(
    report: ResearchReport, *, max_verified: int = 10, max_unverified: int = 10, max_provenance: int = 40
) -> dict:
    """Bound a report into a redacted, JSON-safe dict for the action ledger and API.

    Field values and quotes are already redacted and length-bounded at the model layer; this
    only caps list sizes so a run can never write an unbounded result into the ledger.
    """

    return {
        "objective": report.objective,
        "entity": report.entity,
        "verified": [_record_payload(item) for item in report.verified[:max_verified]],
        "could_not_verify": [_record_payload(item) for item in report.could_not_verify[:max_unverified]],
        "provenance": report.provenance[:max_provenance],
        "coverage_notes": report.coverage_notes[:10],
        "next_search_plan": report.next_search_plan[:10],
        "questions_for_user": report.questions_for_user[:5],
        "rounds_run": report.rounds_run,
    }
