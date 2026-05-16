from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


ApprovalLevel = Literal["org_control", "manager", "human"]
AuditEventType = Literal[
    "request_received",
    "manager_handoff",
    "worker_handoff",
    "worker_return",
    "policy_block",
    "policy_evaluation",
    "agent_message",
    "system_health",
]


class PolicyDecision(BaseModel):
    allowed: bool
    reason: str
    required_approval_level: ApprovalLevel | None = None


class HealthResponse(BaseModel):
    status: str
    service: str


class ModelInfo(BaseModel):
    id: str
    provider: str = "litellm"
    mode: str = "chat"


class OrgRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)
    department: str = Field(default="general", min_length=1, max_length=128)
    requester: str = Field(default="user", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)


class HandoffInfo(BaseModel):
    request_id: str
    handoff_id: str
    from_agent: str
    to_agent: str
    department: str
    expires_at: datetime
    used: bool = False


class WorkerResult(BaseModel):
    agent: str
    content: str
    model_used: str


class OrgResponse(BaseModel):
    request_id: str
    final_response: str
    manager: str
    workers: list[WorkerResult]
    policy_decisions: list[PolicyDecision]
    handoffs: list[HandoffInfo] = Field(default_factory=list)


class AgentMessageRequest(BaseModel):
    request_id: str | None = Field(default=None, max_length=128)
    handoff_id: str | None = Field(default=None, max_length=128)
    from_agent: str = Field(min_length=1, max_length=128)
    to_agent: str = Field(min_length=1, max_length=128)
    department: str = Field(default="general", min_length=1, max_length=128)
    message: str = Field(default="", max_length=10_000)
    action_type: str | None = Field(default=None, max_length=128)
    artifact_status: str | None = Field(default=None, max_length=64)
    through_org_control: bool = False


class AgentMessageResponse(BaseModel):
    request_id: str
    decision: PolicyDecision
    proposed_artifact_status: str | None = None


class PolicyEvaluationResponse(BaseModel):
    decision: PolicyDecision
    proposed_artifact_status: str | None = None


class AuditRecord(BaseModel):
    request_id: str
    timestamp: datetime
    event_type: AuditEventType
    from_agent: str
    to_agent: str
    department: str
    allowed: bool
    reason: str
    message_summary: str
    model_used: str | None = None
    trace_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuditQueryResponse(BaseModel):
    request_id: str
    records: list[AuditRecord]
