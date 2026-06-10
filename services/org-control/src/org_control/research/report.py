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

from org_control.research.models import EvidenceRecord, EvidenceSet, FetchedDoc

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


def _record_payload(
    item: VerifiedRecord, sanitize, *, max_fields: int = 40, quote_max: int = 240
) -> dict:
    record = item.record
    return {
        "title": sanitize(record.title),
        "primary_url": record.primary_url,
        "verdict": item.verdict,
        "rank_score": item.rank_score,
        "support_score": record.support_score,
        "freshness": record.freshness,
        "flags": record.flags[:10],
        "fields": [
            {
                "field": claim.field,
                "value": sanitize(claim.value),
                "support": claim.support,
                "quote": sanitize(claim.quote[:quote_max]),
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
    caps list sizes so a run can never write an unbounded result into the ledger, and strips
    any URL inside free text that is not in the run's provenance (the documented grounding
    rule that in-prose links must come from fetched pages only).
    """

    from org_control.research.grounding import strip_unevidenced_urls

    evidence = EvidenceSet(docs=[FetchedDoc(url=url) for url in report.provenance])

    def sanitize(text: str) -> str:
        return strip_unevidenced_urls(text, evidence)

    return {
        "objective": report.objective,
        "entity": report.entity,
        "verified": [_record_payload(item, sanitize) for item in report.verified[:max_verified]],
        "could_not_verify": [
            _record_payload(item, sanitize) for item in report.could_not_verify[:max_unverified]
        ],
        "provenance": report.provenance[:max_provenance],
        "coverage_notes": [sanitize(note) for note in report.coverage_notes[:10]],
        "next_search_plan": report.next_search_plan[:10],
        "questions_for_user": [sanitize(question) for question in report.questions_for_user[:5]],
        "rounds_run": report.rounds_run,
    }
