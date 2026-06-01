from __future__ import annotations

from typing import TypedDict

from org_control.models import HandoffInfo, PolicyDecision, WorkerResult


class SupervisorState(TypedDict):
    request_id: str
    message: str
    memory_context: str
    department: str
    route: str
    visited_workers: list[str]
    workers: list[WorkerResult]
    handoffs: list[HandoffInfo]
    policy_decisions: list[PolicyDecision]
    final_response: str
