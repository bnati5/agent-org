"""The research pipeline: spec -> plan -> acquire -> guard -> verify -> report.

This is the orchestrator. Acquisition I/O is injected as two callables so the whole pipeline
runs and is tested offline:

- ``search_fn(subqueries) -> list[str]``: return candidate URLs for a set of sub-queries.
- ``fetch_fn(urls) -> list[FetchedDoc]``: fetch and extract page text for those URLs.

In production (Phase 4) these are backed by the SearXNG ``SearchExecutor`` and the
browser-worker extractor. Here the contract is all that matters: every record the pipeline
emits has been through the grounding guard, so no fetched-but-unverified value and no
invented URL can reach the report. The corrective loop re-acquires up to
``research_max_rounds`` times while the verified count is short of the target and new
evidence is still arriving.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from org_control.config import Settings
from org_control.llm import LLMClient
from org_control.research.extract import propose_records
from org_control.research.grounding import GroundingGuard, apply_grounding_guard, normalize_url
from org_control.research.models import AcquisitionObstacle, EvidenceRecord, EvidenceSet, FetchedDoc
from org_control.research.planner import SubQuery, build_plan
from org_control.research.report import ResearchReport, VerifiedRecord
from org_control.research.spec import ResearchSpec, compile_spec
from org_control.research.trace import ResearchTrace
from org_control.research.verify import chain_of_verification, verify_records

SearchFn = Callable[[list[SubQuery]], list[str]]
FetchFn = Callable[[list[str]], list[FetchedDoc]]
ObstaclesFn = Callable[[], list[AcquisitionObstacle]]


def _unverified_required(verified: list[VerifiedRecord], spec: ResearchSpec) -> list[str]:
    """Required fields that are Unknown in a majority of the best records."""

    good = [item for item in verified if item.verdict == "verified"] or verified
    if not good:
        return spec.required_fields()
    missing: list[str] = []
    for name in spec.required_fields():
        unknown = sum(
            1
            for item in good
            if (item.record.field_map().get(name) is None or item.record.field_map()[name].support == "unknown")
        )
        if unknown * 2 > len(good):
            missing.append(name)
    return missing


def _coverage_notes(verified: list[VerifiedRecord], spec: ResearchSpec, provenance_count: int) -> list[str]:
    good = [item for item in verified if item.verdict == "verified"]
    notes = [
        f"verified {len(good)} of a target {spec.max_results}; "
        f"{len(verified) - len(good)} candidates could not be verified from {provenance_count} fetched pages",
    ]
    missing = _unverified_required(verified, spec)
    if missing:
        notes.append("required fields often missing from sources: " + ", ".join(missing))
    if not good:
        notes.append(
            "no result could be fully verified; treat the could-not-verify list as leads, not confirmed options"
        )
    return notes


def _requirements(
    obstacles: list[AcquisitionObstacle], verified: list[VerifiedRecord], spec: ResearchSpec
) -> list[str]:
    """Turn acquisition obstacles and evidence gaps into concrete next-step requirements.

    The contract is proactive: the report never just says a source failed, it says what
    getting further requires and which approval unlocks it. Built deterministically in
    code so the behavior never depends on a model's mood. The damage-prevention line is
    restated where it applies: CAPTCHA bypass is never offered as an unlock.
    """

    def hosts(kind: str) -> list[str]:
        return sorted({item.host for item in obstacles if item.kind == kind})[:4]

    requirements: list[str] = []
    blocked = hosts("bot_blocked")
    if blocked:
        requirements.append(
            "blocked by anti-bot protection: "
            + ", ".join(blocked)
            + ". Getting further requires a supervised browser session you approve, or an "
            "operator-provided account login (a step_up action). CAPTCHA bypass is never attempted."
        )
    thin = hosts("thin_content")
    if thin:
        requirements.append(
            "served little readable content to the automated browser: "
            + ", ".join(thin)
            + ". A supervised browser session would see what a human sees on these sites."
        )
    failed = hosts("fetch_failed")
    if failed:
        requirements.append(
            "could not be fetched this run: "
            + ", ".join(failed)
            + ". A retry or a longer run budget is required."
        )
    missing = _unverified_required(verified, spec)
    if missing:
        requirements.append(
            "not stated on the public pages fetched: "
            + ", ".join(missing)
            + ". Confirming these requires the provider's own page through a supervised "
            "session, or asking the provider directly."
        )
    return requirements[:6]


def _questions_for_user(verified: list[VerifiedRecord], spec: ResearchSpec) -> list[str]:
    missing = _unverified_required(verified, spec)
    questions: list[str] = []
    if missing:
        questions.append(
            "Several sources did not state: "
            + ", ".join(missing)
            + ". Do you want me to open a supervised browser session (or use a login you provide) to confirm these?"
        )
    return questions


def run_research(
    request: str,
    *,
    search_fn: SearchFn,
    fetch_fn: FetchFn,
    obstacles_fn: ObstaclesFn | None = None,
    llm: LLMClient | None = None,
    settings: Settings | None = None,
    now: datetime | None = None,
    trace: ResearchTrace | None = None,
) -> ResearchReport:
    settings = settings or Settings()
    # Telemetry is always on; without an injected trace it stays in-memory only (no sink).
    # Wrapping the llm counts and times every model call, the run's dominant cost.
    trace = trace or ResearchTrace(run_id="local", topic=request)
    llm = trace.wrap_llm(llm)
    spec = compile_spec(request, llm=llm, settings=settings)
    trace.emit(
        "spec_compiled",
        objective=spec.objective,
        entity=spec.entity,
        required_fields=len(spec.required_fields()),
    )
    plan = build_plan(spec, settings=settings)
    trace.emit("plan_built", subqueries=len(plan.subqueries))
    guard = GroundingGuard(freshness_max_age_days=spec.freshness_max_age_days)

    blocklist = [token.lower() for token in spec.source_blocklist if token.strip()]

    def _blocked(url: str) -> bool:
        host = normalize_url(url).split("/", 1)[0].split("?", 1)[0]
        return any(token in host for token in blocklist)

    docs_by_url: dict[str, FetchedDoc] = {}
    records_by_url: dict[str, list[EvidenceRecord]] = {}
    subqueries = list(plan.subqueries)
    verified: list[VerifiedRecord] = []
    rounds_run = 0

    for _ in range(settings.research_max_rounds):
        rounds_run += 1
        trace.emit("round_started", round=rounds_run, subqueries=len(subqueries))
        candidate_urls = list(dict.fromkeys(search_fn(subqueries)))
        new_urls = [
            url
            for url in candidate_urls
            if normalize_url(url) not in docs_by_url and not _blocked(url)
        ]
        trace.emit(
            "search_completed",
            round=rounds_run,
            candidate_urls=len(candidate_urls),
            new_urls=len(new_urls),
        )
        fetched = fetch_fn(new_urls) if new_urls else []
        added = False
        for doc in fetched:
            key = normalize_url(doc.url)
            if key and key not in docs_by_url and not _blocked(doc.url):
                docs_by_url[key] = doc
                added = True
        trace.add("pages_fetched", len(fetched))
        trace.emit(
            "fetch_completed", round=rounds_run, fetched=len(fetched), total_pages=len(docs_by_url)
        )

        evidence = EvidenceSet(docs=list(docs_by_url.values()))
        # Extract each page once and cache it; rounds re-guard cached records rather than
        # re-calling the model on pages already seen (model calls are the scarce resource).
        pending = [(key, doc) for key, doc in docs_by_url.items() if key not in records_by_url]
        for index, (key, doc) in enumerate(pending, start=1):
            # Emitted before the model call so live progress shows the page being worked on.
            trace.emit(
                "extract_page",
                round=rounds_run,
                page=index,
                of=len(pending),
                host=key.split("/", 1)[0].split("?", 1)[0],
            )
            records_by_url[key] = propose_records(doc, spec, llm=llm, settings=settings)
            trace.add("pages_extracted", 1)
        proposed = [record for records in records_by_url.values() for record in records]
        trace.emit("extract_completed", round=rounds_run, candidate_records=len(proposed))
        guarded = apply_grounding_guard(
            proposed, evidence, required_fields=spec.required_fields(), guard=guard, now=now
        )
        trace.emit(
            "guard_completed",
            round=rounds_run,
            kept=len(guarded.kept),
            dropped=len(proposed) - len(guarded.kept),
        )
        # Chain-of-verification: semantic check of each quoted claim against its own quote,
        # then re-guard so any downgraded claims are re-scored deterministically.
        cove_revised = chain_of_verification(
            guarded.kept, llm=llm, settings=settings, required_fields=spec.required_fields()
        )
        if cove_revised is not guarded.kept:
            guarded = apply_grounding_guard(
                cove_revised, evidence, required_fields=spec.required_fields(), guard=guard, now=now
            )
        verified = verify_records(guarded.kept, settings=settings)

        good = [item for item in verified if item.verdict == "verified"]
        trace.emit(
            "verify_completed",
            round=rounds_run,
            verified=len(good),
            candidates=len(verified),
        )
        if len(good) >= spec.max_results:
            break
        if not added and rounds_run > 1:
            # Corrective loop made no new evidence available; stop rather than spin.
            break
        # Corrective re-acquisition, CRAG-style: target the fields that are still missing
        # with field-specific queries, plus the broad discover sweep as a fallback.
        missing = _unverified_required(verified, spec)
        targeted = [
            SubQuery(
                query=" ".join(part for part in (spec.entity, location, field_name) if part).strip(),
                purpose="targeted",
                location=location,
                target_fields=[field_name],
            )
            for field_name in missing
            for location in (spec.locations[:3] or [""])
        ]
        discover = [sq for sq in plan.subqueries if sq.purpose == "discover"]
        subqueries = (targeted + discover)[: settings.research_max_subqueries] or plan.subqueries

    good = [item for item in verified if item.verdict == "verified"][: spec.max_results]
    could_not = [item for item in verified if item.verdict != "verified"]
    provenance = [doc.url for doc in docs_by_url.values()]
    obstacles = obstacles_fn() if obstacles_fn is not None else []
    trace.finish(
        "completed",
        rounds=rounds_run,
        verified=len(good),
        could_not_verify=len(could_not),
        pages=len(provenance),
    )

    return ResearchReport(
        telemetry=trace.summary(),
        objective=spec.objective,
        entity=spec.entity,
        verified=good,
        could_not_verify=could_not,
        provenance=provenance,
        coverage_notes=plan.notes + _coverage_notes(verified, spec, len(provenance)),
        next_search_plan=[sq.query for sq in plan.subqueries[:8]],
        questions_for_user=_questions_for_user(verified, spec),
        requirements=_requirements(obstacles, verified, spec),
        rounds_run=rounds_run,
    )
