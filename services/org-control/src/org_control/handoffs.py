from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import uuid4

from org_control.models import AgentMessageRequest, HandoffInfo, PolicyDecision
from org_control.policies import evaluate_message


@dataclass
class PendingHandoff:
    request_id: str
    handoff_id: str
    from_agent: str
    to_agent: str
    department: str
    expires_at: datetime
    used: bool = False

    def to_info(self) -> HandoffInfo:
        return HandoffInfo(
            request_id=self.request_id,
            handoff_id=self.handoff_id,
            from_agent=self.from_agent,
            to_agent=self.to_agent,
            department=self.department,
            expires_at=self.expires_at,
            used=self.used,
        )


class HandoffRegistry:
    def __init__(self, ttl_seconds: int = 300):
        self.ttl_seconds = ttl_seconds
        self._lock = Lock()
        self._handoffs: dict[str, PendingHandoff] = {}

    def issue(self, *, request_id: str, from_agent: str, to_agent: str, department: str) -> HandoffInfo:
        handoff = PendingHandoff(
            request_id=request_id,
            handoff_id=str(uuid4()),
            from_agent=from_agent,
            to_agent=to_agent,
            department=department,
            expires_at=datetime.now(UTC) + timedelta(seconds=self.ttl_seconds),
        )
        with self._lock:
            self._handoffs[handoff.handoff_id] = handoff
        return handoff.to_info()

    def list_for_request(self, request_id: str) -> list[HandoffInfo]:
        with self._lock:
            return [handoff.to_info() for handoff in self._handoffs.values() if handoff.request_id == request_id]

    def validate_and_consume(self, request: AgentMessageRequest) -> PolicyDecision:
        if not request.request_id or not request.handoff_id:
            return PolicyDecision(
                allowed=False,
                reason="privileged agent message requires request_id and handoff_id",
                required_approval_level="org_control",
            )

        with self._lock:
            handoff = self._handoffs.get(request.handoff_id)
            if handoff is None:
                return PolicyDecision(
                    allowed=False,
                    reason="handoff_id is not pending",
                    required_approval_level="org_control",
                )
            if handoff.used:
                return PolicyDecision(
                    allowed=False,
                    reason="handoff_id was already consumed",
                    required_approval_level="org_control",
                )
            if handoff.expires_at <= datetime.now(UTC):
                return PolicyDecision(
                    allowed=False,
                    reason="handoff_id is expired",
                    required_approval_level="org_control",
                )
            if (
                handoff.request_id != request.request_id
                or handoff.from_agent != request.from_agent
                or handoff.to_agent != request.to_agent
                or handoff.department != request.department
            ):
                return PolicyDecision(
                    allowed=False,
                    reason="handoff_id does not match request, agents, and department",
                    required_approval_level="org_control",
                )

            decision = evaluate_message(request)
            if decision.allowed:
                handoff.used = True
            return decision
