from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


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
    "action_proposed",
    "action_auto_approved",
    "action_approved",
    "action_rejected",
    "action_executed",
    "action_failed",
    "action_dry_run",
    "action_awaiting_human",
    "memory_recalled",
    "memory_written",
    "memory_rejected",
    "research_autoroute",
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


MemoryTarget = Literal["memory", "user"]


class MemoryEntry(BaseModel):
    target: MemoryTarget
    content: str


class MemoryListResponse(BaseModel):
    entries: list[MemoryEntry]


class MemoryRememberRequest(BaseModel):
    target: MemoryTarget = "memory"
    content: str = Field(min_length=1, max_length=500)
    source: str = Field(default="operator", min_length=1, max_length=128)


class MemoryRememberResponse(BaseModel):
    request_id: str
    stored: bool
    reason: str
    entry: MemoryEntry | None = None


class BrowserReadRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    department: str = Field(default="browser", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)
    include_screenshot: bool = False


class BrowserReadResponse(BaseModel):
    request_id: str
    action_id: str
    title: str
    final_url: str
    text: str
    status_code: int
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


class BrowserExtractRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    department: str = Field(default="browser", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)
    include_screenshot: bool = False


class BrowserExtractLink(BaseModel):
    text: str
    url: str


class BrowserExtractResponse(BaseModel):
    request_id: str
    action_id: str
    title: str
    final_url: str
    markdown: str
    text: str
    links: list[BrowserExtractLink] = Field(default_factory=list)
    metadata: dict[str, str] = Field(default_factory=dict)
    model_used: str = "none"
    status_code: int
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


BrowserActionName = Literal["click", "type", "select", "submit"]
MAX_BROWSER_WORKFLOW_STEPS = 8


class BrowserActionRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    action: BrowserActionName
    selector: str = Field(min_length=1, max_length=512)
    text: str | None = Field(default=None, max_length=2_000)
    value: str | None = Field(default=None, max_length=512)
    department: str = Field(default="browser", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)
    include_screenshot: bool = False


class BrowserActionResponse(BaseModel):
    request_id: str
    action_id: str
    title: str
    final_url: str
    text: str
    status_code: int | None = None
    action: BrowserActionName
    selector: str
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


class BrowserWorkflowStep(BaseModel):
    action: BrowserActionName
    selector: str = Field(min_length=1, max_length=512)
    text: str | None = Field(default=None, max_length=2_000)
    value: str | None = Field(default=None, max_length=512)
    note: str = Field(default="", max_length=240)


class BrowserWorkflowRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4_096)
    steps: list[BrowserWorkflowStep] = Field(min_length=1, max_length=MAX_BROWSER_WORKFLOW_STEPS)
    department: str = Field(default="browser", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)
    include_screenshot: bool = False


class BrowserWorkflowStepResult(BaseModel):
    index: int
    action: BrowserActionName
    selector: str
    final_url: str
    title: str
    status: str = "completed"


class BrowserWorkflowResponse(BaseModel):
    request_id: str
    action_id: str
    title: str
    final_url: str
    text: str
    status_code: int | None = None
    steps: list[BrowserWorkflowStepResult]
    truncated: bool = False
    screenshot_base64: str | None = None
    screenshot_mime: str | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=5, ge=1, le=10)
    department: str = Field(default="search", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)


class SearchResult(BaseModel):
    title: str
    url: str
    content: str = ""
    engine: str | None = None
    score: float | None = None


class SearchResponse(BaseModel):
    request_id: str
    action_id: str
    query: str
    results: list[SearchResult]
    truncated: bool = False
    filtered_count: int = 0


class DailyAssistRequest(BaseModel):
    task: str = Field(min_length=1, max_length=1_000)
    content: str | None = Field(default=None, max_length=20_000)
    urls: list[str] = Field(default_factory=list, max_length=3)
    tone: str = Field(default="clear", min_length=1, max_length=80)
    department: str = Field(default="daily_life", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)

    @model_validator(mode="after")
    def normalize_inputs(self):
        self.task = self.task.strip()
        self.tone = " ".join(self.tone.strip().split()) or "clear"
        self.urls = [url.strip() for url in self.urls if url and url.strip()]
        if self.content is not None:
            self.content = self.content.strip()
        if not self.task:
            raise ValueError("daily assistant task is required")
        return self


class DailyAssistStage(BaseModel):
    worker: str
    model_used: str


class DailyAssistResponse(BaseModel):
    request_id: str
    action_id: str
    task: str
    summary: str
    draft_reply: str = ""
    key_points: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    stages: list[DailyAssistStage] = Field(default_factory=list)
    model_used: str = "none"
    truncated: bool = False


class ResearchRunRequest(BaseModel):
    # Long enough for a constraint-rich brief; the policy target stays bounded separately.
    topic: str = Field(min_length=1, max_length=8_000)
    department: str = Field(default="research", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)


class ResearchRunResponse(BaseModel):
    request_id: str
    action_id: str
    objective: str
    entity: str = "result"
    verified: list[dict] = Field(default_factory=list)
    could_not_verify: list[dict] = Field(default_factory=list)
    provenance: list[str] = Field(default_factory=list)
    coverage_notes: list[str] = Field(default_factory=list)
    next_search_plan: list[str] = Field(default_factory=list)
    questions_for_user: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    rounds_run: int = 0
    # Bounded run telemetry (stage timings, model call counts) from ResearchTrace.
    telemetry: dict = Field(default_factory=dict)


class ResearchProgressResponse(BaseModel):
    """Live or last-known progress of a research run, read from the progress store."""

    found: bool = False
    run_id: str = ""
    topic: str = ""
    status: str = ""
    stage: str = ""
    detail: dict = Field(default_factory=dict)
    started_at: str = ""
    updated_at: str = ""
    elapsed_seconds: float = 0.0
    counters: dict = Field(default_factory=dict)
    events: list[dict] = Field(default_factory=list)


class OpportunityScanRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=512)
    max_leads: int = Field(default=3, ge=1, le=8)
    department: str = Field(default="discovery", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)


class OpportunityLead(BaseModel):
    title: str
    url: str
    snippet: str = ""
    triage: str = ""
    score: float | None = None


class OpportunityStage(BaseModel):
    worker: str
    model_used: str


class OpportunityCandidate(BaseModel):
    title: str
    summary: str = ""
    score: int = Field(default=50, ge=0, le=100)
    time_to_test: str = ""
    cost: str = ""
    legality: str = ""
    risk: str = "low"
    evidence: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class OpportunityScanResponse(BaseModel):
    request_id: str
    action_id: str
    topic: str
    report: str
    candidates: list[OpportunityCandidate] = Field(default_factory=list)
    leads: list[OpportunityLead] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    stages: list[OpportunityStage] = Field(default_factory=list)
    model_used: str = "none"
    engine_used: str = "builtin"
    truncated: bool = False


class WorkItem(BaseModel):
    action_id: str
    request_id: str
    department: str
    action_type: str
    status: str
    risk: str
    created_at: datetime
    updated_at: datetime
    summary: str


class WorkItemsResponse(BaseModel):
    items: list[WorkItem] = Field(default_factory=list)


class JobRecord(BaseModel):
    """Durable record of a background job (Slice 3B)."""

    job_id: str
    kind: str
    status: str
    action_id: str | None = None
    created_at: str = ""
    updated_at: str = ""
    error: str | None = None
    detail: dict = Field(default_factory=dict)


class JobsListResponse(BaseModel):
    items: list[JobRecord] = Field(default_factory=list)


class ResearchJobResponse(BaseModel):
    """Returned when a research run is submitted asynchronously: poll the job, then read the
    action result and live progress with the existing endpoints."""

    job_id: str
    action_id: str
    request_id: str
    status: str = "queued"


class PendingTask(BaseModel):
    """One item in the owner's queue of things waiting on a human."""

    action_id: str
    action_type: str
    department: str
    status: str
    target: str = ""
    # What the owner needs to do: "approve" a proposed action, or "resume" a paused one.
    needs: str = "review"
    awaiting: str = ""
    updated_at: datetime


class PendingTasksResponse(BaseModel):
    items: list[PendingTask] = Field(default_factory=list)


MaintenanceStatus = Literal["passed", "failed", "degraded", "unknown"]
MaintenanceCheckStatus = Literal["passed", "failed", "warning", "skipped", "unknown"]


class MaintenanceCheck(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    status: MaintenanceCheckStatus = "unknown"
    summary: str = Field(default="", max_length=700)
    duration_ms: int | None = Field(default=None, ge=0)


class MaintenanceFinding(BaseModel):
    severity: Literal["info", "low", "medium", "high"] = "low"
    title: str = Field(min_length=1, max_length=180)
    summary: str = Field(default="", max_length=900)
    recommended_action: str = Field(default="", max_length=700)


class MaintenanceActionSummary(BaseModel):
    action_id: str = Field(default="", max_length=128)
    request_id: str = Field(default="", max_length=128)
    action_type: str = Field(default="", max_length=128)
    status: str = Field(default="", max_length=64)
    summary: str = Field(default="", max_length=700)
    updated_at: datetime | None = None


class MaintenanceReportRequest(BaseModel):
    report_id: str | None = Field(default=None, max_length=128)
    status: MaintenanceStatus = "unknown"
    summary: str = Field(min_length=1, max_length=1_200)
    checks: list[MaintenanceCheck] = Field(default_factory=list, max_length=20)
    findings: list[MaintenanceFinding] = Field(default_factory=list, max_length=20)
    failed_actions: list[MaintenanceActionSummary] = Field(default_factory=list, max_length=12)
    stale_actions: list[MaintenanceActionSummary] = Field(default_factory=list, max_length=12)
    skill_proposals: list[str] = Field(default_factory=list, max_length=10)
    recommended_next_actions: list[str] = Field(default_factory=list, max_length=10)
    github_issue_url: str = Field(default="", max_length=512)
    github_pr_url: str = Field(default="", max_length=512)
    source: str = Field(default="api", min_length=1, max_length=128)


class MaintenanceReportResponse(BaseModel):
    report_id: str
    request_id: str
    action_id: str
    created_at: datetime
    status: MaintenanceStatus
    summary: str
    checks: list[MaintenanceCheck] = Field(default_factory=list)
    findings: list[MaintenanceFinding] = Field(default_factory=list)
    failed_actions: list[MaintenanceActionSummary] = Field(default_factory=list)
    stale_actions: list[MaintenanceActionSummary] = Field(default_factory=list)
    skill_proposals: list[str] = Field(default_factory=list)
    recommended_next_actions: list[str] = Field(default_factory=list)
    github_issue_url: str = ""
    github_pr_url: str = ""
    truncated: bool = False


class MaintenanceLatestResponse(BaseModel):
    report: MaintenanceReportResponse | None = None


class ModelEvalCheckResult(BaseModel):
    name: str
    passed: bool
    detail: str = Field(default="", max_length=240)


class ModelEvalTaskResult(BaseModel):
    task_id: str
    model: str
    latency_ms: int = Field(default=0, ge=0)
    output_chars: int = Field(default=0, ge=0)
    check_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    checks: list[ModelEvalCheckResult] = Field(default_factory=list)
    error: str = Field(default="", max_length=400)


class ModelEvalRanking(BaseModel):
    model: str
    rank: int = Field(ge=1)
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    check_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_latency_ms: int = Field(default=0, ge=0)
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class ModelEvalRoleResult(BaseModel):
    role: str
    candidates: list[str] = Field(default_factory=list)
    rankings: list[ModelEvalRanking] = Field(default_factory=list)
    task_results: list[ModelEvalTaskResult] = Field(default_factory=list)
    comparisons: int = Field(default=0, ge=0)


class ModelEvalRoutingProposal(BaseModel):
    role: str
    current_model: str
    recommended_model: str
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    check_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = Field(default="", max_length=400)


class ModelEvalRequest(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=12)
    candidates: list[str] = Field(default_factory=list, max_length=8)
    judge_model: str | None = Field(default=None, max_length=128)
    samples_per_task: int = Field(default=1, ge=1, le=3)
    validate_judge: bool = False
    department: str = Field(default="model_lab", min_length=1, max_length=128)
    source: str = Field(default="api", min_length=1, max_length=128)


class ModelEvalResponse(BaseModel):
    request_id: str
    action_id: str
    created_at: datetime
    mode: str = "stub"
    judge_model: str = ""
    judge_agreement: float | None = None
    candidates: list[str] = Field(default_factory=list)
    roles: list[ModelEvalRoleResult] = Field(default_factory=list)
    proposed_routing: list[ModelEvalRoutingProposal] = Field(default_factory=list)
    judge_caveat: str = ""
    truncated: bool = False


ActionStatus = Literal[
    "proposed", "approved", "rejected", "executed", "blocked", "failed", "awaiting_human"
]
ActionRisk = Literal["low", "medium", "high"]


class ActionProposalRequest(BaseModel):
    request_id: str | None = Field(default=None, max_length=128)
    proposer: str = Field(default="org_control", min_length=1, max_length=128)
    department: str = Field(default="general", min_length=1, max_length=128)
    action_type: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=512)
    description: str = Field(min_length=1, max_length=2_000)
    risk: ActionRisk = "medium"
    payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def payload_must_be_small(self):
        # 10k bounds ledger writes while letting a constraint-rich research brief
        # (research_run topic_full, capped at 8k by policy) travel intact.
        payload_size = len(str(self.payload))
        if payload_size > 10_000:
            raise ValueError("action payload is too large")
        return self


class ActionDecisionRequest(BaseModel):
    actor: str = Field(default="human", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=2_000)


class ActionExecuteRequest(BaseModel):
    actor: str = Field(default="org_control", min_length=1, max_length=128)
    dry_run: bool = False


class ActionRecord(BaseModel):
    action_id: str
    request_id: str
    created_at: datetime
    updated_at: datetime
    status: ActionStatus
    proposer: str
    department: str
    action_type: str
    target: str
    description: str
    risk: ActionRisk
    decision: PolicyDecision
    payload: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None


class ActionListResponse(BaseModel):
    actions: list[ActionRecord]


class ActionExecuteResponse(BaseModel):
    action: ActionRecord
    output: dict[str, Any] | None = None
