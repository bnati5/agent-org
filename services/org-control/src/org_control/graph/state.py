from __future__ import annotations

from typing import TypedDict

from org_control.models import PolicyDecision, WorkerResult


class SupervisorState(TypedDict):
    request_id: str
    message: str
    department: str
    route: str
    visited_workers: list[str]
    workers: list[WorkerResult]
    policy_decisions: list[PolicyDecision]
    final_response: str
