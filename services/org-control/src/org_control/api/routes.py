from __future__ import annotations

import os
import tempfile
from secrets import compare_digest
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from org_control.actions import ActionLedger
from org_control.audit import AuditLogger, summarize_message
from org_control.config import Settings
from org_control.graph.daily import daily_content_is_safe
from org_control.graph.supervisor import SupervisorRunner
from org_control.handoffs import HandoffRegistry
from org_control.jobs import JobRunner
from org_control.llm import LLMClient
from org_control.maintenance import (
    build_lightweight_review,
    maintenance_response_from_action,
    sanitize_maintenance_report,
)
from org_control.memory import MemoryWriteResult, SharedMemoryStore
from org_control.model_routing import request_is_research_shaped
from org_control.research import format_report_text
from org_control.research.trace import ProgressStore
from org_control.models import (
    ActionDecisionRequest,
    ActionExecuteRequest,
    ActionExecuteResponse,
    ActionListResponse,
    ActionProposalRequest,
    ActionRecord,
    AgentMessageRequest,
    AgentMessageResponse,
    AuditQueryResponse,
    AuditRecord,
    BrowserActionRequest,
    BrowserExtractRequest,
    BrowserExtractResponse,
    BrowserReadRequest,
    BrowserReadResponse,
    BrowserWorkflowRequest,
    DailyAssistRequest,
    DailyAssistResponse,
    HealthResponse,
    ModelInfo,
    MemoryEntry,
    MemoryListResponse,
    MemoryRememberRequest,
    MemoryRememberResponse,
    MaintenanceLatestResponse,
    MaintenanceReportRequest,
    MaintenanceReportResponse,
    ModelEvalRequest,
    ModelEvalResponse,
    JobRecord,
    JobsListResponse,
    OpportunityScanRequest,
    OpportunityScanResponse,
    PendingTask,
    PendingTasksResponse,
    ResearchJobResponse,
    ResearchProgressResponse,
    ResearchRunRequest,
    ResearchRunResponse,
    OrgRequest,
    OrgResponse,
    WorkerResult,
    PolicyDecision,
    PolicyEvaluationResponse,
    SearchRequest,
    SearchResponse,
    WorkItem,
    WorkItemsResponse,
)
from org_control.policies import evaluate_message


def _is_privileged_sender(agent: str) -> bool:
    return agent.endswith("_manager") or agent in {
        "executive_manager",
        "department_manager",
        "manager_agent",
        "org_control",
    }


def _proposed_artifact_status(request: AgentMessageRequest, allowed: bool) -> str | None:
    if request.action_type == "knowledge_write" and not allowed:
        return "draft"
    return None


def _public_agent_message_decision(request: AgentMessageRequest, handoffs: HandoffRegistry) -> PolicyDecision:
    if _is_privileged_sender(request.from_agent):
        return handoffs.validate_and_consume(request)
    return evaluate_message(request)


def _policy_event_type(decision: PolicyDecision, default_event: str):
    if not decision.allowed:
        return "policy_block"
    return default_event


def _request_block_event_type(decision: PolicyDecision):
    if not decision.allowed:
        return "policy_block"
    return "request_received"


def _privileged_sender_block(request: AgentMessageRequest) -> PolicyDecision:
    privileged_from_agent = request.from_agent.endswith("_manager") or request.from_agent in {
        "executive_manager",
        "department_manager",
        "manager_agent",
        "org_control",
    }
    if privileged_from_agent:
        return PolicyDecision(
            allowed=False,
            reason="public agent-message endpoint cannot assert privileged sender identity",
            required_approval_level="org_control",
        )
    return evaluate_message(request)


def _browser_safe_org_response(response: OrgResponse, request: Request) -> OrgResponse:
    surface = request.headers.get("X-Agent-Org-Surface", "").strip().lower()
    if surface == "control_room":
        return response.model_copy(update={"handoffs": []})
    return response


def create_router(
    settings: Settings,
    audit: AuditLogger,
    llm: LLMClient,
    handoffs: HandoffRegistry,
    memory: SharedMemoryStore,
    job_runner: JobRunner | None = None,
) -> APIRouter:
    router = APIRouter()
    actions = ActionLedger(settings=settings, audit=audit, llm=llm)
    jobs = job_runner if job_runner is not None else JobRunner(settings)

    def require_gateway_token(request: Request) -> None:
        expected = settings.org_control_gateway_token.strip()
        if not expected:
            return
        provided = request.headers.get("X-Agent-Org-Token", "")
        if not provided or not compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="valid org-control gateway token required",
            )

    def require_human_approval_token(request: Request) -> None:
        expected = settings.human_approval_token.strip()
        if not expected or compare_digest(expected.encode(), settings.org_control_gateway_token.strip().encode()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="a distinct human approval token is not configured",
            )
        provided = request.headers.get("X-Agent-Org-Human-Token", "")
        if not provided or not compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="valid human approval token required",
            )

    def authenticated_actor(request: Request) -> str:
        if "X-Agent-Org-Human-Token" in request.headers:
            require_human_approval_token(request)
            return "human"
        return "gateway"

    def audit_memory_write(*, request_id: str, result: MemoryWriteResult, source: str) -> None:
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type="memory_written" if result.stored else "memory_rejected",
                from_agent=source,
                to_agent="shared_memory",
                department="memory",
                allowed=result.stored,
                reason=result.reason,
                message_summary=summarize_message(result.content),
                model_used=None,
                trace_id=None,
                metadata={"target": result.target},
            )
        )

    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok", service=settings.app_name)

    @router.get("/ready", response_model=HealthResponse)
    def ready() -> HealthResponse:
        settings.audit_dir.mkdir(parents=True, exist_ok=True)
        memory.ensure_ready()
        return HealthResponse(status="ready", service=settings.app_name)

    @router.get("/v1/models", response_model=list[ModelInfo], dependencies=[Depends(require_gateway_token)])
    def models() -> list[ModelInfo]:
        return [
            ModelInfo(id=settings.default_model),
            ModelInfo(id=settings.reason_model),
            ModelInfo(id=settings.code_model),
            ModelInfo(id=settings.uncensored_model),
            ModelInfo(id=settings.fast_router_model),
        ]

    @router.post(
        "/v1/models/evaluate",
        response_model=ModelEvalResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def evaluate_models(request: ModelEvalRequest) -> ModelEvalResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="model_eval",
                target="model_eval",
                description=f"Run model evaluation suites from {request.source}.",
                risk="low",
                payload={
                    "roles": request.roles,
                    "candidates": request.candidates,
                    "judge_model": request.judge_model,
                    "samples_per_task": request.samples_per_task,
                    "validate_judge": request.validate_judge,
                },
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="model evaluation failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return ModelEvalResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            created_at=result.action.updated_at,
            **result.output,
        )

    @router.post("/v1/browser/read", response_model=BrowserReadResponse, dependencies=[Depends(require_gateway_token)])
    def browser_read(request: BrowserReadRequest) -> BrowserReadResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="browser_read",
                target=request.url,
                description=f"Read public URL from {request.source}.",
                risk="low",
                payload={"include_screenshot": request.include_screenshot},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)

        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="browser read failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return BrowserReadResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post("/v1/browser/extract", response_model=BrowserExtractResponse, dependencies=[Depends(require_gateway_token)])
    def browser_extract(request: BrowserExtractRequest) -> BrowserExtractResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="web_scrape",
                target=request.url,
                description=f"Extract public URL from {request.source}.",
                risk="low",
                payload={"include_screenshot": request.include_screenshot},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)

        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="browser extract failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return BrowserExtractResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post("/v1/browser/action", response_model=ActionRecord, dependencies=[Depends(require_gateway_token)])
    def browser_action(request: BrowserActionRequest) -> ActionRecord:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="browser_write",
                target=request.url,
                description=f"Run one supervised browser {request.action} action from {request.source}.",
                risk="medium",
                payload={
                    "action": request.action,
                    "selector": request.selector,
                    "text": request.text,
                    "value": request.value,
                    "include_screenshot": request.include_screenshot,
                },
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        return action

    @router.post("/v1/browser/workflow", response_model=ActionRecord, dependencies=[Depends(require_gateway_token)])
    def browser_workflow(request: BrowserWorkflowRequest) -> ActionRecord:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="browser_workflow",
                target=request.url,
                description=f"Run supervised browser workflow with {len(request.steps)} steps from {request.source}.",
                risk="medium",
                payload={
                    "steps": [step.model_dump(exclude_none=True) for step in request.steps],
                    "include_screenshot": request.include_screenshot,
                },
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        return action

    @router.post("/v1/search", response_model=SearchResponse, dependencies=[Depends(require_gateway_token)])
    def web_search(request: SearchRequest) -> SearchResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="web_search",
                target=request.query,
                description=f"Search the public web from {request.source}.",
                risk="low",
                payload={"limit": request.limit},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="web search failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return SearchResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post(
        "/v1/opportunities/scan",
        response_model=OpportunityScanResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def opportunities_scan(request: OpportunityScanRequest) -> OpportunityScanResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="opportunity_scan",
                target=request.topic,
                description=f"Scan opportunities for the topic from {request.source}.",
                risk="low",
                payload={"max_leads": request.max_leads},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="opportunity scan failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return OpportunityScanResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post(
        "/v1/research/run",
        response_model=ResearchRunResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def research_run(request: ResearchRunRequest) -> ResearchRunResponse:
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="research_run",
                target=" ".join(request.topic.split())[:500],
                description=f"Run grounded deep research for the topic from {request.source}.",
                risk="low",
                payload={"topic_full": request.topic},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="research run failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return ResearchRunResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post(
        "/v1/research/jobs",
        response_model=ResearchJobResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def research_run_async(request: ResearchRunRequest) -> ResearchJobResponse:
        """Submit a research run as a durable background job and return immediately.

        A grounded run takes minutes; this hands back a job id so the caller never holds the
        request open. Poll ``GET /v1/jobs/{job_id}`` for status, ``GET /v1/research/progress``
        for the live stage, and ``GET /v1/actions/{action_id}`` for the verified report.
        """

        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department=request.department,
                action_type="research_run",
                target=" ".join(request.topic.split())[:500],
                description=f"Run grounded deep research for the topic from {request.source}.",
                risk="low",
                payload={"topic_full": request.topic},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)

        action_id = action.action_id

        def _run() -> None:
            result = actions.execute(action_id, ActionExecuteRequest(actor="job"))
            if result is None or result.output is None or "error" in (result.output or {}):
                raise RuntimeError("research run failed")

        job_id = jobs.submit(
            "research_run",
            _run,
            action_id=action_id,
            detail={"objective": action.target},
        )
        return ResearchJobResponse(
            job_id=job_id, action_id=action_id, request_id=action.request_id, status="queued"
        )

    @router.get("/v1/jobs/{job_id}", response_model=JobRecord, dependencies=[Depends(require_gateway_token)])
    def get_job(job_id: str) -> JobRecord:
        record = jobs.get(job_id)
        if record is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job not found")
        return JobRecord(**record)

    @router.get("/v1/jobs", response_model=JobsListResponse, dependencies=[Depends(require_gateway_token)])
    def list_jobs(limit: int | None = None) -> JobsListResponse:
        bounded = settings.jobs_recent_limit if limit is None else max(1, min(limit, settings.jobs_recent_limit))
        return JobsListResponse(items=[JobRecord(**record) for record in jobs.recent(bounded)])

    @router.get(
        "/v1/research/progress",
        response_model=ResearchProgressResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def research_progress(run_id: str | None = None) -> ResearchProgressResponse:
        """Live (or last-known) progress of a research run.

        The run itself is a synchronous, multi-minute POST; this read answers "what is
        it doing right now" from the bounded progress file the trace writes after every
        stage event. With no ``run_id`` the most recently updated run is returned, which
        is the single-operator common case.
        """

        store = ProgressStore(settings)
        snapshot = store.read(run_id) if run_id else store.latest()
        if snapshot is None:
            return ResearchProgressResponse(found=False)
        events = snapshot.get("events") if isinstance(snapshot.get("events"), list) else []
        return ResearchProgressResponse(
            found=True,
            run_id=str(snapshot.get("run_id", "")),
            topic=str(snapshot.get("topic", "")),
            status=str(snapshot.get("status", "")),
            stage=str(snapshot.get("stage", "")),
            detail=snapshot.get("detail") if isinstance(snapshot.get("detail"), dict) else {},
            started_at=str(snapshot.get("started_at", "")),
            updated_at=str(snapshot.get("updated_at", "")),
            elapsed_seconds=float(snapshot.get("elapsed_seconds", 0.0) or 0.0),
            counters=snapshot.get("counters") if isinstance(snapshot.get("counters"), dict) else {},
            events=[event for event in events if isinstance(event, dict)][-30:],
        )

    def _write_daily_content(content: str | None) -> str:
        if not content:
            return ""
        settings.daily_input_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=settings.daily_input_dir,
            delete=False,
            prefix="daily-",
            suffix=".txt",
        ) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            return str(handle.name)

    def _delete_daily_content_path(content_path: str) -> None:
        if not content_path:
            return
        try:
            os.unlink(content_path)
        except OSError:
            pass

    def _record_maintenance_report(request: MaintenanceReportRequest) -> MaintenanceReportResponse:
        try:
            report = sanitize_maintenance_report(request)
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department="maintenance",
                action_type="maintenance_report",
                target=report["report_id"],
                description=report["summary"],
                risk="low",
                payload={"report": report},
            )
        )
        if not action.decision.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
        if action.status != "approved":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="maintenance report failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(result.output["error"]))
        return maintenance_response_from_action(result.action)

    @router.post("/v1/daily/assist", response_model=DailyAssistResponse, dependencies=[Depends(require_gateway_token)])
    def daily_assist(request: DailyAssistRequest) -> DailyAssistResponse:
        content = request.content or ""
        safe_content, content_reason = daily_content_is_safe(content)
        if not safe_content:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=content_reason)
        content_path = _write_daily_content(content)
        try:
            action = actions.propose(
                ActionProposalRequest(
                    proposer="org_control",
                    department=request.department,
                    action_type="daily_assist",
                    target=request.task,
                    description=f"Run draft-only daily assistant from {request.source}.",
                    risk="low",
                    payload={
                        "content_path": content_path,
                        "content_chars": len(content),
                        "has_content": bool(content),
                        "urls": request.urls,
                        "tone": request.tone,
                        "source": request.source,
                    },
                )
            )
            if not action.decision.allowed:
                _delete_daily_content_path(content_path)
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=action.decision.reason)
            if action.status != "approved":
                _delete_daily_content_path(content_path)
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=action.decision.reason)
            result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        except Exception:
            _delete_daily_content_path(content_path)
            raise
        if result is None or result.output is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="daily assistant failed")
        if "error" in result.output:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(result.output["error"]))
        return DailyAssistResponse(
            request_id=result.action.request_id,
            action_id=result.action.action_id,
            **result.output,
        )

    @router.post(
        "/v1/maintenance/reports",
        response_model=MaintenanceReportResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def create_maintenance_report(request: MaintenanceReportRequest) -> MaintenanceReportResponse:
        return _record_maintenance_report(request)

    @router.get(
        "/v1/maintenance/reports/latest",
        response_model=MaintenanceLatestResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def latest_maintenance_report() -> MaintenanceLatestResponse:
        records = [
            record
            for record in actions.list()
            if record.action_type == "maintenance_report" and record.status == "executed" and record.result
        ]
        if not records:
            return MaintenanceLatestResponse(report=None)
        records.sort(key=lambda record: record.updated_at, reverse=True)
        return MaintenanceLatestResponse(report=maintenance_response_from_action(records[0]))

    @router.post(
        "/v1/maintenance/review",
        response_model=MaintenanceReportResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def review_maintenance() -> MaintenanceReportResponse:
        report = build_lightweight_review(settings, actions.list())
        return _record_maintenance_report(report)

    @router.get("/v1/work-items", response_model=WorkItemsResponse, dependencies=[Depends(require_gateway_token)])
    def work_items(limit: int | None = None) -> WorkItemsResponse:
        bounded = settings.work_items_max if limit is None else max(1, min(limit, settings.work_items_max))
        records = actions.recent(limit=bounded)
        return WorkItemsResponse(
            items=[
                WorkItem(
                    action_id=record.action_id,
                    request_id=record.request_id,
                    department=record.department,
                    action_type=record.action_type,
                    status=record.status,
                    risk=record.risk,
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                    summary=summarize_message(f"{record.action_type} {record.target} {record.description}"),
                )
                for record in records
            ]
        )

    @router.get("/v1/tasks/pending", response_model=PendingTasksResponse, dependencies=[Depends(require_gateway_token)])
    def pending_tasks(limit: int | None = None) -> PendingTasksResponse:
        """The owner's queue: every action waiting on a human, newest first.

        A proposed action needs the owner to approve it; an awaiting_human action (a signup
        paused at a CAPTCHA or verification) needs the owner to solve that step and resume. This
        is the single inbox the owner works through, and the fallback for anything the agent
        cannot do autonomously.
        """

        bounded = settings.work_items_max if limit is None else max(1, min(limit, settings.work_items_max))
        items: list[PendingTask] = []
        for record in actions.recent(limit=settings.work_items_max):
            if record.status == "proposed":
                needs, awaiting = "approve", record.decision.reason
            elif record.status == "awaiting_human":
                needs = "resume"
                awaiting = str((record.result or {}).get("awaiting", "")) if isinstance(record.result, dict) else ""
            else:
                continue
            items.append(
                PendingTask(
                    action_id=record.action_id,
                    action_type=record.action_type,
                    department=record.department,
                    status=record.status,
                    target=summarize_message(record.target, limit=200),
                    needs=needs,
                    awaiting=summarize_message(awaiting, limit=200),
                    updated_at=record.updated_at,
                )
            )
            if len(items) >= bounded:
                break
        return PendingTasksResponse(items=items)

    def _research_autoroute_response(request: OrgRequest, request_id: str) -> OrgResponse | None:
        """Force research-shaped free-form requests through the grounded department.

        Returns None on any policy block or execution failure so the caller falls back to
        the supervisor; the deterministic route must never make the org less available.
        """

        action = actions.propose(
            ActionProposalRequest(
                proposer="org_control",
                department="research",
                action_type="research_run",
                target=" ".join(request.message.split())[:500],
                description=f"Grounded research autoroute from {request.source}.",
                risk="low",
                payload={"topic_full": request.message[:8_000]},
            )
        )
        if not action.decision.allowed or action.status != "approved":
            return None
        result = actions.execute(action.action_id, ActionExecuteRequest(actor="org_control"))
        if result is None or result.output is None or "error" in result.output:
            return None
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type="research_autoroute",
                from_agent="org_control",
                to_agent="research_department",
                department="research",
                allowed=True,
                reason="research-shaped request deterministically routed to the grounded research department",
                message_summary=summarize_message(request.message),
                model_used=None,
                trace_id=None,
                metadata={"action_id": result.action.action_id, "source": request.source},
            )
        )
        coverage = "; ".join(result.output.get("coverage_notes") or [])[:400]
        return OrgResponse(
            request_id=request_id,
            final_response=format_report_text(result.output),
            manager="research_department",
            workers=[
                WorkerResult(
                    agent="grounded_research",
                    content=coverage or "grounded research run completed",
                    model_used="grounded_research_pipeline",
                )
            ],
            policy_decisions=[action.decision],
            handoffs=[],
        )

    @router.post("/v1/org/request", response_model=OrgResponse, dependencies=[Depends(require_gateway_token)])
    def org_request(request: OrgRequest, http_request: Request) -> OrgResponse:
        request_id = str(uuid4())
        decision = evaluate_message(
            AgentMessageRequest(
                from_agent=request.requester,
                to_agent="org_control",
                department=request.department,
                message=request.message,
            )
        )
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type=_request_block_event_type(decision),
                from_agent=request.requester,
                to_agent="org_control",
                department=request.department,
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(request.message),
                model_used=None,
                trace_id=None,
                metadata={"source": request.source},
            )
        )
        if not decision.allowed:
            return OrgResponse(
                request_id=request_id,
                final_response="Request blocked by policy.",
                manager="org_control",
                workers=[],
                policy_decisions=[decision],
                handoffs=[],
            )

        for result in memory.curate_message(request.message):
            audit_memory_write(request_id=request_id, result=result, source="org_control_curator")
        memory_context = memory.render_context()
        if memory_context:
            entries = memory.list_entries()
            audit.write(
                AuditRecord(
                    request_id=request_id,
                    timestamp=datetime.now(UTC),
                    event_type="memory_recalled",
                    from_agent="shared_memory",
                    to_agent="executive_manager",
                    department=request.department,
                    allowed=True,
                    reason="bounded persistent memory recalled for supervisor context",
                    message_summary="persistent memory recalled",
                    model_used=None,
                    trace_id=None,
                    metadata={
                        "user_entry_count": len(entries["user"]),
                        "memory_entry_count": len(entries["memory"]),
                    },
                )
            )
        response = None
        if settings.research_autoroute and request_is_research_shaped(request.message):
            response = _research_autoroute_response(request, request_id)
        if response is None:
            runner = SupervisorRunner(settings=settings, audit=audit, llm=llm, handoffs=handoffs)
            response = runner.run(
                request_id=request_id,
                message=request.message,
                department=request.department,
                memory_context=memory_context,
            )
        memory.record_turn(
            request_id=request_id,
            user_message=request.message,
            assistant_response=response.final_response,
        )
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type="memory_written",
                from_agent="org_control",
                to_agent="shared_memory_history",
                department=request.department,
                allowed=True,
                reason="bounded redacted work history stored",
                message_summary=summarize_message(request.message),
                model_used=None,
                trace_id=None,
                metadata={"target": "HISTORY.jsonl"},
            )
        )
        response.policy_decisions.insert(0, decision)
        return _browser_safe_org_response(response, http_request)

    @router.get("/v1/memory", response_model=MemoryListResponse, dependencies=[Depends(require_gateway_token)])
    def list_memory() -> MemoryListResponse:
        entries = memory.list_entries()
        return MemoryListResponse(
            entries=[
                *[MemoryEntry(target="user", content=content) for content in entries["user"]],
                *[MemoryEntry(target="memory", content=content) for content in entries["memory"]],
            ]
        )

    @router.post(
        "/v1/memory/remember",
        response_model=MemoryRememberResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def remember(request: MemoryRememberRequest) -> MemoryRememberResponse:
        request_id = str(uuid4())
        result = memory.add(target=request.target, content=request.content)
        audit_memory_write(request_id=request_id, result=result, source=request.source)
        entry = MemoryEntry(target=result.target, content=result.content) if result.stored else None
        return MemoryRememberResponse(request_id=request_id, stored=result.stored, reason=result.reason, entry=entry)

    @router.post(
        "/v1/org/policy/evaluate",
        response_model=PolicyEvaluationResponse,
        dependencies=[Depends(require_gateway_token)],
    )
    def policy_evaluate(request: AgentMessageRequest) -> PolicyEvaluationResponse:
        decision = _privileged_sender_block(request) if _is_privileged_sender(request.from_agent) else evaluate_message(request)
        return PolicyEvaluationResponse(
            decision=decision,
            proposed_artifact_status=_proposed_artifact_status(request, decision.allowed),
        )

    @router.post("/v1/org/agent-message", response_model=AgentMessageResponse, dependencies=[Depends(require_gateway_token)])
    def agent_message(request: AgentMessageRequest) -> AgentMessageResponse:
        request_id = str(uuid4())
        decision = _public_agent_message_decision(request, handoffs)
        proposed_status = _proposed_artifact_status(request, decision.allowed)
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type=_policy_event_type(decision, "agent_message"),
                from_agent=request.from_agent,
                to_agent=request.to_agent,
                department=request.department,
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(request.message),
                model_used=None,
                trace_id=None,
                metadata={"proposed_artifact_status": proposed_status} if proposed_status else {},
            )
        )
        return AgentMessageResponse(
            request_id=request_id,
            decision=decision,
            proposed_artifact_status=proposed_status,
        )

    @router.get("/v1/audit/{request_id}", response_model=AuditQueryResponse, dependencies=[Depends(require_gateway_token)])
    def get_audit(request_id: str) -> AuditQueryResponse:
        return AuditQueryResponse(request_id=request_id, records=audit.get_records(request_id))

    @router.post("/v1/actions/propose", response_model=ActionRecord, dependencies=[Depends(require_gateway_token)])
    def propose_action(request: ActionProposalRequest, actor: str = Depends(authenticated_actor)) -> ActionRecord:
        return actions.propose(request.model_copy(update={"proposer": actor}))

    @router.get("/v1/actions", response_model=ActionListResponse, dependencies=[Depends(require_gateway_token)])
    def list_actions(request_id: str | None = None) -> ActionListResponse:
        return ActionListResponse(actions=actions.list(request_id=request_id))

    @router.get("/v1/actions/{action_id}", response_model=ActionRecord, dependencies=[Depends(require_gateway_token)])
    def get_action(action_id: str) -> ActionRecord:
        action = actions.get(action_id)
        if action is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
        return action

    @router.post(
        "/v1/actions/{action_id}/approve",
        response_model=ActionRecord,
        dependencies=[Depends(require_gateway_token), Depends(require_human_approval_token)],
    )
    def approve_action(action_id: str, request: ActionDecisionRequest) -> ActionRecord:
        if request.actor != "human":
            request = request.model_copy(update={"actor": "gateway"})
        action = actions.approve(action_id, request)
        if action is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
        return action

    @router.post("/v1/actions/{action_id}/reject", response_model=ActionRecord, dependencies=[Depends(require_gateway_token)])
    def reject_action(action_id: str, request: ActionDecisionRequest, actor: str = Depends(authenticated_actor)) -> ActionRecord:
        try:
            action = actions.reject(action_id, request.model_copy(update={"actor": actor}))
        except PermissionError as error:
            raise HTTPException(status_code=401, detail="human token required to revoke approval") from error
        if action is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
        return action

    @router.post("/v1/actions/{action_id}/execute", response_model=ActionExecuteResponse, dependencies=[Depends(require_gateway_token)])
    def execute_action(action_id: str, request: ActionExecuteRequest, actor: str = Depends(authenticated_actor)) -> ActionExecuteResponse:
        response = actions.execute(action_id, request.model_copy(update={"actor": actor}))
        if response is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
        return response

    @router.post(
        "/v1/actions/{action_id}/resume",
        response_model=ActionExecuteResponse,
        dependencies=[Depends(require_gateway_token), Depends(require_human_approval_token)],
    )
    def resume_action(action_id: str, request: ActionDecisionRequest) -> ActionExecuteResponse:
        # Resuming a paused signup means the owner is present and just solved a CAPTCHA or
        # verification live, so it carries the same human-approval token as approve.
        response = actions.resume(action_id, request.model_copy(update={"actor": "human"}))
        if response is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
        return response

    return router
