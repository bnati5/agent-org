from __future__ import annotations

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

        report_text = report.content[: self.settings.discovery_report_max_chars]
        sources = self._dedupe([lead["url"] for lead in leads])
        return {
            "topic": clean_topic,
            "report": report_text,
            "leads": leads,
            "sources": sources,
            "stages": stages,
            "model_used": report.model_used,
            "truncated": len(report.content) > len(report_text),
        }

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
