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
    # Proactive next steps: what getting further requires (supervised session, login,
    # longer budget), never a bare cannot. Built deterministically by the pipeline.
    requirements: list[str] = Field(default_factory=list)
    rounds_run: int = 0
    # Bounded run telemetry from ResearchTrace.summary(): stage timings and counters,
    # so the ledger answers "where did the minutes go" for every run.
    telemetry: dict = Field(default_factory=dict)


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
        "requirements": [sanitize(item) for item in report.requirements[:6]],
        "rounds_run": report.rounds_run,
        "telemetry": dict(report.telemetry),
    }


def format_report_text(payload: dict) -> str:
    """Render a report payload as plain chat text for Telegram and the org request path.

    Mirrors the Hermes formatting contract: verified results with real links and honest
    Unknowns first, then the explicit could-not-verify list, coverage notes, and questions.
    """

    lines = [f"Grounded research: {payload.get('objective', '')}"]
    verified = payload.get("verified") if isinstance(payload.get("verified"), list) else []
    if verified:
        lines.append("")
        lines.append(f"Verified results ({len(verified)}), every fact quoted from a fetched page:")
        for index, record in enumerate(verified, start=1):
            lines.append(f"{index}. {record.get('title', '')}")
            lines.append(f"   link: {record.get('primary_url', '')}")
            lines.append(
                f"   support: {float(record.get('support_score', 0.0)):.0%}, "
                f"freshness: {record.get('freshness', 'unknown')}"
            )
            for field in record.get("fields", []):
                lines.append(f"   - {field.get('field', '')}: {field.get('value', '')}")
            for note in record.get("verification_notes", [])[:3]:
                lines.append(f"   note: {note}")
    else:
        lines.append("")
        lines.append(
            "No result could be fully verified from fetched pages this run. "
            "Nothing is invented to fill the gap."
        )
    could_not = payload.get("could_not_verify") if isinstance(payload.get("could_not_verify"), list) else []
    partial = [
        record
        for record in could_not
        if any(field.get("support") != "unknown" for field in record.get("fields", []))
    ]
    if partial:
        lines.append("")
        lines.append(
            f"Partially verified ({len(partial)}), real pages with quoted facts but gaps to confirm:"
        )
        for record in partial[:5]:
            lines.append(f"- {record.get('title', '')}")
            lines.append(f"  link: {record.get('primary_url', '')}")
            for field in record.get("fields", []):
                if field.get("support") != "unknown":
                    lines.append(f"  - {field.get('field', '')}: {field.get('value', '')}")
            gaps = [
                field.get("field", "")
                for field in record.get("fields", [])
                if field.get("support") == "unknown"
            ]
            if gaps:
                lines.append(f"  confirm before viewing: {', '.join(gaps[:8])}")
    leads = [record for record in could_not if record not in partial]
    if leads:
        lines.append("")
        lines.append(f"Could not verify ({len(leads)}), leads only, not confirmed:")
        for record in leads[:5]:
            lines.append(f"- {record.get('title', '')}: {record.get('primary_url', '')}")
    for key, label in (
        ("coverage_notes", "Coverage:"),
        ("requirements", "To get further, this needs:"),
        ("questions_for_user", "Questions for you:"),
    ):
        items = payload.get(key) if isinstance(payload.get(key), list) else []
        if items:
            lines.append("")
            lines.append(label)
            for item in items:
                lines.append(f"- {item}")
    return "\n".join(lines).strip()
