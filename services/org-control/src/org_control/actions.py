from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from org_control.audit import AuditLogger, redact_text, redact_value, summarize_message
from org_control.config import Settings
from org_control.models import (
    ActionDecisionRequest,
    ActionExecuteRequest,
    ActionExecuteResponse,
    ActionProposalRequest,
    ActionRecord,
    AuditRecord,
    PolicyDecision,
)
from org_control.policies import evaluate_action_execution, evaluate_action_proposal


LOCAL_TEST_PAGE_OUTPUT = {
    "title": "Agent Org Local Test Page",
    "text": "This is a harmless local browser-read target for Phase 0E.",
    "url": "agent-org://local-test-page",
}
SECRET_KEY_PARTS = ("token", "secret", "password", "credential", "api_key", "apikey")


def _redact_action_value(value):
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            safe_key = redact_text(str(key))
            normalized_key = safe_key.lower().replace("-", "_")
            if any(part in normalized_key for part in SECRET_KEY_PARTS):
                redacted[safe_key] = "[redacted]"
            else:
                redacted[safe_key] = _redact_action_value(item)
        return redacted
    if isinstance(value, list):
        return [_redact_action_value(item) for item in value]
    return redact_value(value)


class ActionLedger:
    def __init__(self, settings: Settings, audit: AuditLogger):
        self.action_dir = settings.action_dir
        self.audit = audit

    def _safe_action_id(self, action_id: str) -> str | None:
        try:
            return str(UUID(action_id))
        except ValueError:
            return None

    def _path_for(self, action_id: str) -> Path:
        return self.action_dir / f"{action_id}.json"

    def _write(self, action: ActionRecord) -> ActionRecord:
        safe_action = action.model_copy(
            update={
                "proposer": redact_text(action.proposer),
                "department": redact_text(action.department),
                "target": redact_text(action.target),
                "description": redact_text(action.description),
                "decision": action.decision.model_copy(update={"reason": redact_text(action.decision.reason)}),
                "payload": _redact_action_value(action.payload),
                "result": _redact_action_value(action.result) if action.result is not None else None,
            }
        )
        self.action_dir.mkdir(parents=True, exist_ok=True)
        self._path_for(safe_action.action_id).write_text(safe_action.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return safe_action

    def _audit(
        self,
        *,
        action: ActionRecord,
        event_type: str,
        allowed: bool,
        reason: str,
        actor: str,
    ) -> None:
        self.audit.write(
            AuditRecord(
                request_id=action.request_id,
                timestamp=datetime.now(UTC),
                event_type=event_type,
                from_agent=actor,
                to_agent="action_ledger",
                department=action.department,
                allowed=allowed,
                reason=reason,
                message_summary=summarize_message(f"{action.action_type} {action.target} {action.description}"),
                model_used=None,
                trace_id=None,
                metadata={
                    "action_id": action.action_id,
                    "action_status": action.status,
                    "action_type": action.action_type,
                    "risk": action.risk,
                },
            )
        )

    def propose(self, request: ActionProposalRequest) -> ActionRecord:
        now = datetime.now(UTC)
        decision = evaluate_action_proposal(request)
        request_id = request.request_id or str(uuid4())
        action = ActionRecord(
            action_id=str(uuid4()),
            request_id=request_id,
            created_at=now,
            updated_at=now,
            status="proposed" if decision.allowed else "blocked",
            proposer=request.proposer,
            department=request.department,
            action_type=request.action_type,
            target=request.target,
            description=request.description,
            risk=request.risk,
            decision=decision,
            payload=request.payload,
            result=None,
        )
        action = self._write(action)
        self._audit(
            action=action,
            event_type="action_proposed" if decision.allowed else "policy_block",
            allowed=decision.allowed,
            reason=decision.reason,
            actor=request.proposer,
        )
        return action

    def get(self, action_id: str) -> ActionRecord | None:
        safe_action_id = self._safe_action_id(action_id)
        if safe_action_id is None:
            return None
        path = self._path_for(safe_action_id)
        if not path.exists():
            return None
        return ActionRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def list(self, request_id: str | None = None) -> list[ActionRecord]:
        if not self.action_dir.exists():
            return []
        actions: list[ActionRecord] = []
        for path in sorted(self.action_dir.glob("*.json")):
            action = ActionRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
            if request_id is None or action.request_id == request_id:
                actions.append(action)
        return actions

    def approve(self, action_id: str, request: ActionDecisionRequest) -> ActionRecord | None:
        action = self.get(action_id)
        if action is None:
            return None
        if action.status != "proposed":
            decision = PolicyDecision(
                allowed=False,
                reason=f"cannot approve action with status {action.status}",
                required_approval_level="human",
            )
            action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            action = self._write(action)
            self._audit(action=action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return action
        if request.actor != "human":
            decision = PolicyDecision(
                allowed=False,
                reason="only human can approve external actions in Phase 0E",
                required_approval_level="human",
            )
            action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            action = self._write(action)
            self._audit(action=action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return action
        decision = PolicyDecision(allowed=True, reason=request.reason or "approved")
        action = action.model_copy(update={"status": "approved", "decision": decision, "updated_at": datetime.now(UTC)})
        action = self._write(action)
        self._audit(action=action, event_type="action_approved", allowed=True, reason=request.reason or "approved", actor=request.actor)
        return action

    def reject(self, action_id: str, request: ActionDecisionRequest) -> ActionRecord | None:
        action = self.get(action_id)
        if action is None:
            return None
        if action.status not in {"proposed", "approved"}:
            decision = PolicyDecision(
                allowed=False,
                reason=f"cannot reject action with status {action.status}",
                required_approval_level="human",
            )
            action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            action = self._write(action)
            self._audit(action=action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return action
        action = action.model_copy(update={"status": "rejected", "updated_at": datetime.now(UTC)})
        action = self._write(action)
        self._audit(action=action, event_type="action_rejected", allowed=False, reason=request.reason or "rejected", actor=request.actor)
        return action

    def execute(self, action_id: str, request: ActionExecuteRequest) -> ActionExecuteResponse | None:
        action = self.get(action_id)
        if action is None:
            return None
        decision = evaluate_action_execution(action)
        if not decision.allowed:
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "allowed": False,
                    "reason": decision.reason,
                    "required_approval_level": decision.required_approval_level,
                }
                self._audit(action=action, event_type="action_dry_run", allowed=False, reason=decision.reason, actor=request.actor)
                return ActionExecuteResponse(action=action, output=output)
            action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            action = self._write(action)
            self._audit(action=action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return ActionExecuteResponse(action=action, output=None)

        output = LOCAL_TEST_PAGE_OUTPUT if not request.dry_run else {"dry_run": True, **LOCAL_TEST_PAGE_OUTPUT}
        if request.dry_run:
            self._audit(action=action, event_type="action_dry_run", allowed=True, reason=decision.reason, actor=request.actor)
            return ActionExecuteResponse(action=action, output=output)

        action = action.model_copy(
            update={
                "status": "executed",
                "decision": decision,
                "updated_at": datetime.now(UTC),
                "result": output,
            }
        )
        action = self._write(action)
        self._audit(action=action, event_type="action_executed", allowed=True, reason=decision.reason, actor=request.actor)
        return ActionExecuteResponse(action=action, output=output)
