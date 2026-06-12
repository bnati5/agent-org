"""Typed data model for grounded deep research.

Every result the research department emits is built from these shapes. The defining
property is that a value carries its own evidence: which source stated it, the verbatim
quote that supports it, when the source was fetched, and (when the page exposes it) the
date the source itself declares. The grounding guard in :mod:`grounding` enforces that
property; these models only describe it.

All text is bounded and secret-redacted on the way in so a record can never carry an
unbounded blob or a leaked token into audit, memory, or the chat boundary.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from org_control.audit import SECRET_PATTERNS, redact_text

Support = Literal["quoted", "inferred", "unknown"]
"""How well a field value is supported.

- ``quoted``: a verbatim span of the fetched source text supports the value.
- ``inferred``: the value is a defensible read of a fetched source but not a direct quote.
- ``unknown``: there is no usable support; the value must be reported as ``Unknown``.
"""

Freshness = Literal["fresh", "stale", "unknown"]
"""Whether a record falls inside the requested freshness window."""

UNKNOWN_VALUE = "Unknown"

_FIELD_VALUE_MAX = 600
_QUOTE_MAX = 600
_TITLE_MAX = 240
_URL_MAX = 1_000
_TEXT_MAX = 60_000


def _bounded(value: object, limit: int) -> str:
    """Redact secrets, strip control characters, collapse to a bounded single block."""

    text = redact_text(str(value if value is not None else ""))
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 0x20)
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def clamp_text(value: object, limit: int) -> str:
    """Public bound-and-redact helper shared across the research package."""

    return _bounded(value, limit)


ObstacleKind = Literal["bot_blocked", "fetch_failed", "thin_content"]


class AcquisitionObstacle(BaseModel):
    """One reason a source could not contribute evidence this run, keyed by host.

    The proactive-requirements contract turns these into "getting further requires X"
    lines in the report, so a blocked source becomes a concrete next step for the user,
    never a silent gap or a bare cannot.
    """

    host: str
    kind: ObstacleKind


class FieldClaim(BaseModel):
    """One field of a result plus the evidence that backs it."""

    field: str
    value: str = UNKNOWN_VALUE
    support: Support = "unknown"
    quote: str = ""
    source_url: str = ""
    source_date: str = ""
    fetched_at: str = ""

    @field_validator("field")
    @classmethod
    def _bound_field(cls, value: str) -> str:
        return _bounded(value, 120)

    @field_validator("value")
    @classmethod
    def _bound_value(cls, value: str) -> str:
        return _bounded(value, _FIELD_VALUE_MAX) or UNKNOWN_VALUE

    @field_validator("quote")
    @classmethod
    def _bound_quote(cls, value: str) -> str:
        return _bounded(value, _QUOTE_MAX)

    @field_validator("source_url")
    @classmethod
    def _bound_url(cls, value: str) -> str:
        return _bounded(value, _URL_MAX)

    def as_unknown(self) -> "FieldClaim":
        """Return a copy of this claim downgraded to an unsupported ``Unknown``."""

        return self.model_copy(
            update={
                "value": UNKNOWN_VALUE,
                "support": "unknown",
                "quote": "",
                "source_date": "",
            }
        )


class EvidenceRecord(BaseModel):
    """One candidate result (for example a single rental listing)."""

    record_id: str
    title: str = ""
    primary_url: str = ""
    fields: list[FieldClaim] = Field(default_factory=list)
    support_score: float = 0.0
    freshness: Freshness = "unknown"
    flags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def _bound_title(cls, value: str) -> str:
        return _bounded(value, _TITLE_MAX)

    @field_validator("primary_url")
    @classmethod
    def _bound_primary_url(cls, value: str) -> str:
        return _bounded(value, _URL_MAX)

    def field_map(self) -> dict[str, FieldClaim]:
        return {claim.field: claim for claim in self.fields}


class FetchedDoc(BaseModel):
    """A page the system actually fetched this run.

    The guard checks every quote against ``text`` for the matching ``url`` and uses
    ``source_date``/``fetched_at`` for freshness. A claim whose source is not one of the
    fetched docs cannot survive the guard.
    """

    url: str
    text: str = ""
    fetched_at: str = ""
    source_date: str = ""

    @field_validator("url")
    @classmethod
    def _bound_url(cls, value: str) -> str:
        return _bounded(value, _URL_MAX)

    @field_validator("text")
    @classmethod
    def _bound_text(cls, value: str) -> str:
        # Redact secrets WITHOUT collapsing whitespace: line structure drives paragraph-level
        # relevance selection and page titles, and quote matching is whitespace-insensitive
        # anyway. (audit.redact_text flattens newlines, which broke both.)
        text = str(value or "")
        for pattern in SECRET_PATTERNS:
            text = pattern.sub("[redacted]", text)
        text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 0x20)
        if len(text) <= _TEXT_MAX:
            return text
        return text[:_TEXT_MAX]


class EvidenceSet(BaseModel):
    """The full set of pages fetched in one research run.

    This is the closed world the guard validates against. Nothing outside it is allowed
    to appear in an output URL or back a quoted field.
    """

    docs: list[FetchedDoc] = Field(default_factory=list)

    def doc_for(self, url: str) -> FetchedDoc | None:
        from org_control.research.grounding import normalize_url

        target = normalize_url(url)
        if not target:
            return None
        for doc in self.docs:
            if normalize_url(doc.url) == target:
                return doc
        return None

    def has_url(self, url: str) -> bool:
        return self.doc_for(url) is not None
