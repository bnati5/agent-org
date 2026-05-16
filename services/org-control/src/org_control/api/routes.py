from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter

from org_control.audit import AuditLogger, summarize_message
from org_control.config import Settings
from org_control.graph.supervisor import SupervisorRunner
from org_control.llm import LLMClient
from org_control.models import (
    AgentMessageRequest,
    AgentMessageResponse,
    AuditQueryResponse,
    AuditRecord,
    HealthResponse,
    ModelInfo,
    OrgRequest,
    OrgResponse,
)
from org_control.policies import evaluate_message


def _public_agent_message_decision(request: AgentMessageRequest):
    privileged_from_agent = request.from_agent.endswith("_manager") or request.from_agent in {
        "executive_manager",
        "department_manager",
        "manager_agent",
        "org_control",
    }
    if privileged_from_agent:
        from org_control.models import PolicyDecision

        return PolicyDecision(
            allowed=False,
            reason="public agent-message endpoint cannot assert privileged sender identity",
            required_approval_level="org_control",
        )
    return evaluate_message(request)


def create_router(settings: Settings, audit: AuditLogger, llm: LLMClient) -> APIRouter:
    router = APIRouter()

    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok", service=settings.app_name)

    @router.get("/v1/models", response_model=list[ModelInfo])
    def models() -> list[ModelInfo]:
        return [
            ModelInfo(id=settings.default_model),
            ModelInfo(id=settings.reason_model),
            ModelInfo(id=settings.code_model),
        ]

    @router.post("/v1/org/request", response_model=OrgResponse)
    def org_request(request: OrgRequest) -> OrgResponse:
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
                event_type="request_received",
                from_agent=request.requester,
                to_agent="org_control",
                department=request.department,
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(request.message),
                model_used=None,
                trace_id=None,
            )
        )
        if not decision.allowed:
            return OrgResponse(
                request_id=request_id,
                final_response="Request blocked by policy.",
                manager="org_control",
                workers=[],
                policy_decisions=[decision],
            )

        runner = SupervisorRunner(settings=settings, audit=audit, llm=llm)
        response = runner.run(request_id=request_id, message=request.message, department=request.department)
        response.policy_decisions.insert(0, decision)
        return response

    @router.post("/v1/org/agent-message", response_model=AgentMessageResponse)
    def agent_message(request: AgentMessageRequest) -> AgentMessageResponse:
        request_id = str(uuid4())
        decision = _public_agent_message_decision(request)
        proposed_status = None
        if request.action_type == "knowledge_write" and not decision.allowed:
            proposed_status = "draft"
        audit.write(
            AuditRecord(
                request_id=request_id,
                timestamp=datetime.now(UTC),
                event_type=request.action_type or "agent_message",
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

    @router.get("/v1/audit/{request_id}", response_model=AuditQueryResponse)
    def get_audit(request_id: str) -> AuditQueryResponse:
        return AuditQueryResponse(request_id=request_id, records=audit.get_records(request_id))

    return router
