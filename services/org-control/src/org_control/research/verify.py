"""Verdict and ranking for guarded records (the CRAG-style sufficiency gate).

Runs after the grounding guard. A record that already survived the guard has only real,
quoted evidence; this stage decides whether that evidence is *enough* to call the record
verified, and ranks survivors. The sufficiency decision is what drives the pipeline's
corrective re-acquisition loop: records that are not sufficiently supported are reported as
needs_verification, not silently promoted.
"""

from __future__ import annotations

from org_control.config import Settings
from org_control.research.models import EvidenceRecord
from org_control.research.report import Verdict, VerifiedRecord


def rank_score(record: EvidenceRecord) -> float:
    """Blend support and freshness into a 0..1 ranking score."""

    score = float(record.support_score)
    if record.freshness == "fresh":
        score += 0.10
    elif record.freshness == "stale":
        score -= 0.20
    if "missing_required" in record.flags:
        score -= 0.30
    if "single_source" in record.flags:
        score -= 0.05
    return round(max(0.0, min(score, 1.0)), 3)


def verdict_for(record: EvidenceRecord, *, min_support: float) -> tuple[Verdict, list[str]]:
    if record.support_score <= 0.0:
        return "rejected", ["no quoted evidence supports any field"]
    notes: list[str] = []
    if "missing_required" in record.flags:
        notes.append("a required field could not be verified from the source")
    if record.freshness == "stale":
        notes.append("the newest supporting source is outside the freshness window")
    if "single_source" in record.flags:
        notes.append("only one source backs this record; a second source would strengthen it")
    if record.support_score < min_support or "missing_required" in record.flags:
        return "needs_verification", notes or ["not enough quoted support to verify"]
    return "verified", notes


def verify_records(
    records: list[EvidenceRecord], *, settings: Settings | None = None
) -> list[VerifiedRecord]:
    settings = settings or Settings()
    min_support = settings.research_min_support
    verified: list[VerifiedRecord] = []
    for record in records:
        verdict, notes = verdict_for(record, min_support=min_support)
        verified.append(
            VerifiedRecord(
                record=record,
                verdict=verdict,
                rank_score=rank_score(record),
                verification_notes=notes,
            )
        )
    verified.sort(key=lambda item: item.rank_score, reverse=True)
    return verified
