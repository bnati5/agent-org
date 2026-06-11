"""The grounding guard: the anti-hallucination invariant expressed as code.

This module is deterministic. It makes no model call and touches no network. Given a set
of draft records and the closed set of pages actually fetched in a run, it enforces:

1. URL allowlist. A record whose ``primary_url`` was not fetched is dropped. This is what
   makes an invented ``https://www.realtor.ca/...`` placeholder or a fabricated address
   impossible to emit.
2. Quote binding. A field claiming ``quoted`` support must carry a verbatim span that
   actually occurs in the fetched text of its source. If it does not, the field is
   downgraded to ``Unknown``.
3. Inference tethering. A field claiming ``inferred`` support must point at a fetched
   source. An inference with no fetched source is downgraded to ``Unknown``.
4. Unknown by rule. Any required field left without support becomes a visible ``Unknown``,
   never a guessed value, and the record is flagged.
5. Scoring. A support score (share of quoted fields) and a freshness verdict are computed
   from the surviving evidence so downstream ranking and verification can trust them.

The full design and rationale live in ``docs/phase2y-grounded-deep-research.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

from org_control.research.models import (
    UNKNOWN_VALUE,
    EvidenceRecord,
    EvidenceSet,
    FetchedDoc,
    FieldClaim,
    Freshness,
)

_URL_IN_TEXT = re.compile(r"https?://[^\s<>)\]\"']+", re.IGNORECASE)
_WS = re.compile(r"\s+")

DEFAULT_MIN_QUOTE_CHARS = 8
DEFAULT_FRESHNESS_MAX_AGE_DAYS = 30


def normalize_url(url: str) -> str:
    """Canonicalize a URL for set membership and quote-source matching.

    Returns a scheme-agnostic ``host/path?query`` identity (lowercased host, no ``www.``,
    no default port, no fragment, no trailing slash) so the same page matches whether it
    arrived as http or https, with or without a trailing slash. Returns ``""`` for
    anything that is not a usable public http(s) URL.
    """

    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return ""
    if parts.scheme.lower() not in {"http", "https"}:
        return ""
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    # IDNA-encode so a unicode host and its punycode form share one identity; the search
    # provider and the browser worker routinely disagree on which form they return.
    try:
        host = host.encode("idna").decode("ascii")
    except (UnicodeError, UnicodeDecodeError):
        pass
    if host.startswith("www."):
        host = host[4:]
    netloc = host
    port = None
    try:
        port = parts.port
    except ValueError:
        return ""
    if port is not None and not (
        (parts.scheme.lower() == "http" and port == 80)
        or (parts.scheme.lower() == "https" and port == 443)
    ):
        netloc = f"{host}:{port}"
    path = parts.path or ""
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    if path == "/":
        path = ""
    # Scheme-agnostic identity: leading "//" keeps urlunsplit well-formed without a scheme.
    return urlunsplit(("", netloc, path, parts.query, "")).lstrip("/") or host


def _norm_ws(text: str) -> str:
    return _WS.sub(" ", str(text or "")).strip().casefold()


def quote_supported_by(quote: str, text: str, min_chars: int = DEFAULT_MIN_QUOTE_CHARS) -> bool:
    """True when ``quote`` is a real, non-trivial span of ``text``.

    Matching is whitespace-insensitive and case-insensitive so reflowed page text still
    matches, but the quote must be at least ``min_chars`` long so a one-word coincidence
    cannot launder an invented value into a ``quoted`` field.
    """

    normalized_quote = _norm_ws(quote)
    if len(normalized_quote) < max(1, min_chars):
        return False
    return normalized_quote in _norm_ws(text)


_DIGIT_GROUP = re.compile(r"\d[\d,.]*")

# Values that MEAN absent. A model that emits these as the value with a real page quote must
# not earn quoted support for them (observed live 2026-06-10: a bot-block page got "verified"
# off five quoted Unknowns).
UNKNOWNISH_VALUES = {
    "unknown",
    "n/a",
    "na",
    "none",
    "null",
    "not specified",
    "not stated",
    "not available",
    "unavailable",
    "not listed",
    "not mentioned",
    "",
}


def value_is_unknownish(value: str) -> bool:
    return " ".join(str(value or "").split()).casefold() in UNKNOWNISH_VALUES


def value_consistent_with_quote(value: str, quote: str) -> bool:
    """Deterministic entailment proxy: every number in the value must appear in the quote.

    Closes the quote-laundering hole where a fabricated value (a rent, an address number, a
    square footage, a transit time) is paired with ANY real but unrelated span of the page.
    Numeric fields are exactly where fabrication does damage, and digit-group containment is
    checkable without a model. Values without digits pass here and are left to the
    chain-of-verification pass, because token-overlap heuristics over-reject legitimate
    yes/no and categorical answers.
    """

    def _groups(text: str) -> list[str]:
        return [group.replace(",", "").rstrip(".") for group in _DIGIT_GROUP.findall(str(text or ""))]

    value_numbers = _groups(value)
    if not value_numbers:
        return True
    quote_numbers = set(_groups(quote))
    flat_quote = _norm_ws(quote).replace(",", "")
    return all(number in quote_numbers or number in flat_quote for number in value_numbers)


def strip_unevidenced_urls(
    text: str, evidence: EvidenceSet, replacement: str = "[unverified link removed]"
) -> str:
    """Remove any link in prose that was not actually fetched this run."""

    def _replace(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(".,;:)]\"'")
        return match.group(0) if evidence.has_url(url) else replacement

    return _URL_IN_TEXT.sub(_replace, str(text or ""))


def _parse_dt(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    candidate = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        # Date-only fallback (e.g. "2026-06-01").
        try:
            parsed = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


@dataclass(frozen=True)
class GroundingGuard:
    """Configuration for one guard pass."""

    min_quote_chars: int = DEFAULT_MIN_QUOTE_CHARS
    freshness_max_age_days: int = DEFAULT_FRESHNESS_MAX_AGE_DAYS


@dataclass
class GuardResult:
    """Outcome of guarding a batch of records."""

    kept: list[EvidenceRecord] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def kept_ids(self) -> list[str]:
        return [record.record_id for record in self.kept]


def _ground_claim(claim: FieldClaim, evidence: EvidenceSet, guard: GroundingGuard) -> FieldClaim:
    if value_is_unknownish(claim.value):
        # An absent value can never be supported evidence, no matter how real the quote is.
        return claim.as_unknown()
    if claim.support == "quoted":
        doc = evidence.doc_for(claim.source_url)
        if doc is None or not quote_supported_by(claim.quote, doc.text, guard.min_quote_chars):
            return claim.as_unknown()
        if not value_consistent_with_quote(claim.value, claim.quote):
            # The quote is real but does not contain the value's numbers: laundering.
            return claim.as_unknown()
        return _fill_dates(claim, doc)
    if claim.support == "inferred":
        doc = evidence.doc_for(claim.source_url)
        if doc is None:
            return claim.as_unknown()
        return _fill_dates(claim, doc)
    # Anything else is treated as unsupported and surfaced as Unknown.
    return claim.as_unknown()


def _fill_dates(claim: FieldClaim, doc: FetchedDoc) -> FieldClaim:
    updates: dict[str, str] = {}
    if not claim.fetched_at and doc.fetched_at:
        updates["fetched_at"] = doc.fetched_at
    if not claim.source_date and doc.source_date:
        updates["source_date"] = doc.source_date
    return claim.model_copy(update=updates) if updates else claim


def _record_freshness(
    record_primary: FetchedDoc | None,
    claims: list[FieldClaim],
    evidence: EvidenceSet,
    guard: GroundingGuard,
    now: datetime,
) -> Freshness:
    dates: list[datetime] = []
    docs: list[FetchedDoc | None] = [record_primary]
    docs.extend(evidence.doc_for(claim.source_url) for claim in claims if claim.support != "unknown")
    for doc in docs:
        if doc is None:
            continue
        parsed = _parse_dt(doc.source_date) or _parse_dt(doc.fetched_at)
        if parsed is not None:
            dates.append(parsed)
    if not dates:
        return "unknown"
    most_recent = max(dates)
    age_days = (now - most_recent).total_seconds() / 86_400.0
    if age_days < -1.0:
        # A future-dated source is a parsing artifact or a fabricated date, not freshness.
        return "unknown"
    return "fresh" if age_days <= guard.freshness_max_age_days else "stale"


def apply_grounding_guard(
    records: list[EvidenceRecord],
    evidence: EvidenceSet,
    *,
    required_fields: list[str] | None = None,
    guard: GroundingGuard | None = None,
    now: datetime | None = None,
) -> GuardResult:
    """Enforce the grounding invariant over a batch of draft records.

    Drops records whose primary source was never fetched, downgrades every unsupported or
    misquoted field to ``Unknown``, fills required fields that are missing with a flagged
    ``Unknown``, and scores each survivor for support and freshness.
    """

    guard = guard or GroundingGuard()
    now = now or datetime.now(UTC)
    required = list(dict.fromkeys(required_fields or []))
    result = GuardResult()

    for record in records:
        primary_doc = evidence.doc_for(record.primary_url)
        if primary_doc is None:
            result.dropped.append((record.record_id, "primary_url not in evidence set"))
            continue

        flags: list[str] = []

        # Dedupe claims per field BEFORE grounding so duplicates can neither inflate the
        # support score nor silently override an earlier value (last-write-wins attack).
        deduped: list[FieldClaim] = []
        first_by_field: dict[str, FieldClaim] = {}
        for claim in record.fields:
            existing = first_by_field.get(claim.field)
            if existing is None:
                first_by_field[claim.field] = claim
                deduped.append(claim)
            elif _norm_ws(claim.value) != _norm_ws(existing.value):
                if "conflicting_claims" not in flags:
                    flags.append("conflicting_claims")

        grounded = [_ground_claim(claim, evidence, guard) for claim in deduped]
        by_field = {claim.field: claim for claim in grounded}
        for required_field in required:
            existing = by_field.get(required_field)
            if existing is None:
                missing = FieldClaim(field=required_field, value=UNKNOWN_VALUE, support="unknown")
                grounded.append(missing)
                by_field[required_field] = missing
            if by_field[required_field].support == "unknown":
                if "missing_required" not in flags:
                    flags.append("missing_required")

        quoted = sum(1 for claim in grounded if claim.support == "quoted")
        scored = len(grounded) or 1
        support_score = round(quoted / scored, 3)

        distinct_sources = {
            normalize_url(claim.source_url)
            for claim in grounded
            if claim.support != "unknown" and normalize_url(claim.source_url)
        }
        if len(distinct_sources) <= 1:
            flags.append("single_source")
        if quoted == 0:
            flags.append("no_quoted_fields")

        freshness = _record_freshness(primary_doc, grounded, evidence, guard, now)

        result.kept.append(
            record.model_copy(
                update={
                    "fields": grounded,
                    "support_score": support_score,
                    "freshness": freshness,
                    "flags": list(dict.fromkeys(record.flags + flags)),
                }
            )
        )

    return result
