"""Structured extraction: turn a fetched page into a candidate record.

The extractor proposes; the grounding guard disposes. For each field in the spec it asks a
model (when available) for a value plus a verbatim quote from the page, and marks the claim
``quoted``. It never decides whether a claim is trustworthy: that is the guard's job, and
the guard will downgrade any claim whose quote is not actually a substring of the fetched
text. In stub/offline mode every field is proposed as ``Unknown``, so the system degrades to
honest emptiness rather than invention.
"""

from __future__ import annotations

import hashlib
import json

from org_control.config import Settings
from org_control.llm import LLMClient
from org_control.research.models import (
    UNKNOWN_VALUE,
    EvidenceRecord,
    FetchedDoc,
    FieldClaim,
    clamp_text,
)
from org_control.research.spec import ResearchSpec

_DOC_TEXT_FOR_MODEL = 12_000


def record_id_for(url: str) -> str:
    from org_control.research.grounding import normalize_url

    key = normalize_url(url) or url
    return "rec-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def _title_from_doc(doc: FetchedDoc) -> str:
    for line in doc.text.splitlines():
        clean = line.strip()
        if len(clean) >= 8:
            return clamp_text(clean, 240)
    return clamp_text(doc.url, 240)


def _unknown_claims(spec: ResearchSpec, doc: FetchedDoc) -> list[FieldClaim]:
    return [
        FieldClaim(field=field.name, value=UNKNOWN_VALUE, support="unknown", source_url=doc.url)
        for field in spec.fields
    ]


_EXTRACT_SYSTEM = (
    "You extract structured fields from a web page. Return ONLY a JSON object mapping each "
    "requested field name to {\"value\": <string>, \"quote\": <verbatim substring of the page "
    "text that proves the value>}. The quote MUST be copied exactly from the page text. If the "
    "page does not state a field, omit that field entirely. Never guess. Never paraphrase a quote."
)


def _llm_extract(doc: FetchedDoc, spec: ResearchSpec, llm: LLMClient, settings: Settings) -> dict | None:
    if settings.model_mode == "stub":
        return None
    field_names = ", ".join(field.name for field in spec.fields)
    prompt = (
        f"{spec.task_system_prompt}\n\n"
        f"Fields to extract: {field_names}\n\n"
        f"Source URL: {doc.url}\n"
        f"Page text:\n{doc.text[:_DOC_TEXT_FOR_MODEL]}"
    )
    try:
        result = llm.complete(
            system=_EXTRACT_SYSTEM,
            prompt=prompt,
            model=settings.default_model,
            response_format={"type": "json_object"},
        )
    except Exception:
        return None
    if result.model_used.startswith("stub/"):
        return None
    start = result.content.find("{")
    end = result.content.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(result.content[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def propose_record(
    doc: FetchedDoc, spec: ResearchSpec, *, llm: LLMClient | None = None, settings: Settings | None = None
) -> EvidenceRecord:
    """Propose one candidate record from one fetched page.

    Claims are proposed as ``quoted`` with the model's quote so the guard can validate them.
    The guard is responsible for downgrading anything whose quote does not check out.
    """

    settings = settings or Settings()
    title = _title_from_doc(doc)
    extracted = _llm_extract(doc, spec, llm, settings) if llm is not None else None

    if not extracted:
        return EvidenceRecord(
            record_id=record_id_for(doc.url),
            title=title,
            primary_url=doc.url,
            fields=_unknown_claims(spec, doc),
        )

    claims: list[FieldClaim] = []
    for field in spec.fields:
        item = extracted.get(field.name)
        value = item.get("value") if isinstance(item, dict) else None
        if value:
            claims.append(
                FieldClaim(
                    field=field.name,
                    value=str(value),
                    support="quoted",
                    quote=str(item.get("quote", "")) if isinstance(item, dict) else "",
                    source_url=doc.url,
                    fetched_at=doc.fetched_at,
                    source_date=doc.source_date,
                )
            )
        else:
            claims.append(FieldClaim(field=field.name, value=UNKNOWN_VALUE, support="unknown", source_url=doc.url))

    return EvidenceRecord(
        record_id=record_id_for(doc.url),
        title=title,
        primary_url=doc.url,
        fields=claims,
    )
