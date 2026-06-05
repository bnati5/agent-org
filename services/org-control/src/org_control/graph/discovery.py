from __future__ import annotations

import json
from datetime import UTC, datetime

from org_control.audit import AuditLogger, summarize_message
from org_control.config import Settings
from org_control.graph.agents import build_discovery_workers
from org_control.graph.pool import run_parallel
from org_control.llm import LLMClient
from org_control.models import AgentMessageRequest, AuditRecord, WorkerResult
from org_control.policies import evaluate_message
from org_control.search import SearchExecutionError, SearchExecutor


class DiscoveryError(RuntimeError):
    pass


# Deterministic fallback signals (salvaged from the earlier phase1e attempt). Used only
# when the model is in stub mode or returns unparseable JSON, so a scan always yields
# actionable, ranked candidates even offline.
VALUE_KEYWORDS = {
    "automation",
    "api",
    "arbitrage",
    "extension",
    "free",
    "github",
    "market",
    "open source",
    "pricing",
    "saas",
    "scrape",
    "tool",
    "trend",
}
RISK_KEYWORDS = {"crypto", "finance", "payment", "trading", "adult", "account", "subscription"}
DEFAULT_NEXT_ACTIONS = (
    "Verify the claim against at least one independent source.",
    "Define a one-hour no-money validation experiment.",
    "Propose any account creation or posting as a supervised action.",
)


class DiscoveryRunner:
    """Opportunity Scout department orchestrator.

    The supervisor of one department: it runs the scout, gathers real public-web
    leads through the existing auto-tier ``web_search`` executor, fans the per-lead
    summarize+triage work out across a bounded thread pool, then verifies and writes
    a ranked report. Workers only ever submit results back here; they never talk to
    each other, so the worker-to-worker policy block is preserved.
    """

    def __init__(self, settings: Settings, llm: LLMClient, search: SearchExecutor, audit: AuditLogger):
        self.settings = settings
        self.llm = llm
        self.search = search
        self.audit = audit
        self.workers = build_discovery_workers(settings)

    def run(self, *, topic: str, request_id: str, department: str, max_leads: int) -> dict:
        clean_topic = topic.strip()
        if not clean_topic:
            raise DiscoveryError("opportunity scan topic is required")
        bounded_leads = max(1, min(max_leads, self.settings.discovery_max_leads))
        stages: list[dict] = []

        scout = self._run_stage("scout_worker", clean_topic, request_id=request_id, department=department)
        stages.append({"worker": scout.agent, "model_used": scout.model_used})

        raw_leads = self._gather_leads(clean_topic, bounded_leads)

        # Fan out per-lead summarize + triage across a bounded pool. Each thunk is
        # self-contained and returns plain data; audit is written after convergence
        # so concurrent threads never contend on the audit log.
        snippet_cap = self.settings.discovery_lead_snippet_max_chars
        thunks = [self._lead_thunk(clean_topic, lead, snippet_cap) for lead in raw_leads]
        triaged = run_parallel(thunks, max_workers=self.settings.discovery_max_parallel)

        leads: list[dict] = []
        for item in triaged:
            scrape_result: WorkerResult = item["scrape"]
            triage_result: WorkerResult = item["triage"]
            self._audit_worker(scrape_result, request_id=request_id, department=department)
            self._audit_worker(triage_result, request_id=request_id, department=department)
            leads.append(
                {
                    "title": item["lead"]["title"],
                    "url": item["lead"]["url"],
                    "snippet": item["lead"]["snippet"][:snippet_cap],
                    "triage": triage_result.content[:snippet_cap],
                    "score": item["lead"].get("score"),
                }
            )
        if triaged:
            stages.append({"worker": "scrape_worker", "model_used": triaged[0]["scrape"].model_used})
            stages.append({"worker": "triage_worker", "model_used": triaged[0]["triage"].model_used})

        leads.sort(key=lambda entry: entry["score"] if entry["score"] is not None else -1.0, reverse=True)

        verify_input = self._verify_prompt(clean_topic, scout.content, leads)
        verify = self._run_stage("verify_worker", verify_input, request_id=request_id, department=department)
        stages.append({"worker": verify.agent, "model_used": verify.model_used})

        report_input = self._report_prompt(clean_topic, scout.content, leads, verify.content)
        report = self._run_stage("report_worker", report_input, request_id=request_id, department=department)
        stages.append({"worker": report.agent, "model_used": report.model_used})

        candidates = self._build_candidates(clean_topic, leads, verify.content)

        report_text = report.content[: self.settings.discovery_report_max_chars]
        sources = self._dedupe([lead["url"] for lead in leads])
        return {
            "topic": clean_topic,
            "report": report_text,
            "candidates": candidates,
            "leads": leads,
            "sources": sources,
            "stages": stages,
            "model_used": report.model_used,
            "truncated": len(report.content) > len(report_text),
        }

    def _build_candidates(self, topic: str, leads: list[dict], verify_text: str) -> list[dict]:
        """Turn leads into structured, ranked, actionable candidates.

        Primary path asks the reasoning model for strict JSON (local JSON mode). Falls
        back to a deterministic keyword heuristic when the model is stubbed or returns
        unparseable output, so the scan always returns ranked candidates.
        """
        candidates: list[dict] = []
        if leads and self.settings.model_mode != "stub":
            candidates = self._llm_candidates(topic, leads, verify_text)
        if not candidates:
            candidates = self._fallback_candidates(topic, leads)
        candidates.sort(key=lambda candidate: candidate.get("score", 0), reverse=True)
        return candidates[:5]

    def _llm_candidates(self, topic: str, leads: list[dict], verify_text: str) -> list[dict]:
        cap = self.settings.discovery_lead_snippet_max_chars
        lead_lines = "\n".join(
            f"- {lead['title']} | {lead['url']} | {lead['snippet'][:300]} | triage: {lead['triage'][:300]}"
            for lead in leads
        )
        prompt = (
            f"Topic: {topic}\nVerification notes: {verify_text[:600]}\nCandidate sources:\n{lead_lines}\n\n"
            'Return JSON only with this shape: {"candidates":[{"title":str,"summary":str,'
            '"score":int 0 to 100,"time_to_test":str,"cost":str,"legality":str,'
            '"risk":"low|medium|high","evidence":[str],"source_urls":[str],"next_actions":[str]}]}. '
            "Rank best first, at most 5 candidates, no prose."
        )
        try:
            result = self.llm.complete(
                system="You score and structure opportunities into strict JSON. Output JSON only, no commentary.",
                prompt=prompt,
                model=self.settings.reason_model,
                response_format={"type": "json_object"},
            )
            data = json.loads(result.content)
        except Exception:
            return []
        raw = data.get("candidates") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return []
        candidates: list[dict] = []
        for item in raw[:5]:
            normalized = self._normalize_candidate(item, cap)
            if normalized:
                candidates.append(normalized)
        return candidates

    def _normalize_candidate(self, item: object, cap: int) -> dict | None:
        if not isinstance(item, dict):
            return None
        title = str(item.get("title") or "").strip()[:180]
        if not title:
            return None
        try:
            score = int(item.get("score", 50))
        except (TypeError, ValueError):
            score = 50
        score = max(0, min(100, score))

        def _strlist(value: object) -> list[str]:
            if not isinstance(value, list):
                return []
            return [str(entry).strip()[:cap] for entry in value if str(entry).strip()][:5]

        risk = item.get("risk")
        return {
            "title": title,
            "summary": str(item.get("summary") or "")[:cap],
            "score": score,
            "time_to_test": str(item.get("time_to_test") or "")[:80],
            "cost": str(item.get("cost") or "")[:80],
            "legality": str(item.get("legality") or "")[:160],
            "risk": risk if risk in {"low", "medium", "high"} else "low",
            "evidence": _strlist(item.get("evidence")),
            "source_urls": _strlist(item.get("source_urls")),
            "next_actions": _strlist(item.get("next_actions")) or list(DEFAULT_NEXT_ACTIONS),
        }

    def _fallback_candidates(self, topic: str, leads: list[dict]) -> list[dict]:
        cap = self.settings.discovery_lead_snippet_max_chars
        candidates: list[dict] = []
        for lead in leads:
            evidence_text = lead.get("triage") or lead.get("snippet") or ""
            combined = f"{topic} {lead.get('title', '')} {evidence_text}".lower()
            value_hits = sum(1 for keyword in VALUE_KEYWORDS if keyword in combined)
            risk_hits = sum(1 for keyword in RISK_KEYWORDS if keyword in combined)
            score = max(0, min(100, 45 + value_hits * 7 - risk_hits * 4))
            cheap = any(keyword in combined for keyword in {"free", "open source", "github", "api", "tool"})
            candidates.append(
                {
                    "title": (lead.get("title") or lead.get("url") or topic)[:180],
                    "summary": evidence_text[:cap],
                    "score": score,
                    "time_to_test": "same day" if cheap else "1 to 3 days",
                    "cost": "free to test" if cheap else "low-cost research",
                    "legality": "public research only; no account, money, or messaging action proposed",
                    "risk": "medium" if risk_hits else "low",
                    "evidence": [evidence_text[:cap]] if evidence_text else [],
                    "source_urls": [lead["url"]] if lead.get("url") else [],
                    "next_actions": list(DEFAULT_NEXT_ACTIONS),
                }
            )
        return candidates

    def _gather_leads(self, topic: str, limit: int) -> list[dict]:
        """Ground the scan in real public-web results.

        Uses the same bounded, SSRF-safe ``web_search`` executor every other
        capability uses. If search is unavailable (offline), the scan still
        completes from the scout's own analysis rather than failing.
        """
        try:
            payload = self.search.search_web(topic, limit=limit)
        except SearchExecutionError:
            return []
        leads: list[dict] = []
        for result in payload.get("results", [])[:limit]:
            leads.append(
                {
                    "title": result.get("title", "") or result.get("url", ""),
                    "url": result.get("url", ""),
                    "snippet": result.get("content", ""),
                    "score": result.get("score"),
                }
            )
        return leads

    def _lead_thunk(self, topic: str, lead: dict, snippet_cap: int):
        def _run() -> dict:
            context = f"Topic: {topic}\nTitle: {lead['title']}\nSnippet: {lead['snippet'][:snippet_cap]}"
            scrape = self.workers["scrape_worker"].run(context, self.llm)
            triage_context = f"{context}\nSummary: {scrape.content[:snippet_cap]}"
            triage = self.workers["triage_worker"].run(triage_context, self.llm)
            return {"lead": lead, "scrape": scrape, "triage": triage}

        return _run

    def _run_stage(self, worker_name: str, message: str, *, request_id: str, department: str) -> WorkerResult:
        result = self.workers[worker_name].run(message, self.llm)
        self._audit_worker(result, request_id=request_id, department=department)
        return result

    def _audit_worker(self, result: WorkerResult, *, request_id: str, department: str) -> None:
        decision = evaluate_message(
            AgentMessageRequest(
                from_agent=result.agent,
                to_agent="same_department_manager",
                department=department,
                message=result.content,
            )
        )
        self.audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type="worker_return",
                from_agent=result.agent,
                to_agent="same_department_manager",
                department=department,
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(result.content),
                model_used=result.model_used,
                trace_id=None,
                metadata={"department_kind": "discovery"},
            )
        )

    def _verify_prompt(self, topic: str, scout_text: str, leads: list[dict]) -> str:
        lead_lines = "\n".join(f"- {lead['title']} ({lead['url']}): {lead['triage']}" for lead in leads) or "- none"
        return f"Topic: {topic}\nScout angles:\n{scout_text}\nCandidate opportunities:\n{lead_lines}"

    def _report_prompt(self, topic: str, scout_text: str, leads: list[dict], verify_text: str) -> str:
        lead_lines = (
            "\n".join(f"- {lead['title']} ({lead['url']}): {lead['triage']}" for lead in leads) or "- none found"
        )
        return (
            f"Topic: {topic}\nScout angles:\n{scout_text}\n"
            f"Triaged opportunities:\n{lead_lines}\nVerification notes:\n{verify_text}"
        )

    def _dedupe(self, urls: list[str]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for url in urls:
            if url and url not in seen:
                seen.add(url)
                ordered.append(url)
        return ordered
