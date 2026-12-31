from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from org_control.audit import AuditLogger, redact_text, redact_value, summarize_message
from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.deep_research import DeepResearchExecutionError, DeepResearchExecutor
from org_control.graph.daily import DailyAssistantError, DailyAssistantRunner
from org_control.graph.discovery import DiscoveryError, DiscoveryRunner
from org_control.graph.model_eval import ModelEvalError, ModelEvalRunner
from org_control.llm import LLMClient
from org_control.maintenance import sanitize_maintenance_report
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
from org_control.research import build_web_acquisition, report_payload, run_research
from org_control.research.trace import ProgressStore, ResearchTrace
from org_control.search import SearchExecutionError, SearchExecutor


LOCAL_TEST_PAGE_OUTPUT = {
    "title": "Agent Org Local Test Page",
    "text": "This is a harmless local browser-read target for Phase 0E.",
    "url": "agent-org://local-test-page",
}
SECRET_KEY_PARTS = ("token", "secret", "password", "credential", "api_key", "apikey")
ACTION_RISK = {
    "browser_read": "low",
    "browser_write": "medium",
    "browser_workflow": "medium",
    "web_search": "low",
    "web_scrape": "low",
    "opportunity_scan": "low",
    "research_run": "low",
    "daily_assist": "low",
    "maintenance_report": "low",
    "model_eval": "low",
    "account_create": "medium",
    "message_send": "medium",
}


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


# None is initial publication. Resuming can reach another human checkpoint.
ALLOWED_TRANSITIONS = {
    None: {"proposed", "approved", "blocked"},
    "proposed": {"approved", "rejected"},
    "approved": {"executed", "failed", "awaiting_human", "rejected"},
    "awaiting_human": {"executed", "failed", "awaiting_human"},
    "executed": set(),
    "failed": set(),
    "rejected": set(),
    "blocked": set(),
}


class ActionLedger:
    def __init__(
        self,
        settings: Settings,
        audit: AuditLogger,
        browser: BrowserExecutor | None = None,
        search: SearchExecutor | None = None,
        llm: LLMClient | None = None,
        deep_research: DeepResearchExecutor | None = None,
    ):
        self.settings = settings
        self.action_dir = settings.action_dir
        self.audit = audit
        self.browser = browser or BrowserExecutor(settings)
        self.search = search or SearchExecutor(settings)
        self.llm = llm
        self.deep_research = deep_research or DeepResearchExecutor(settings)

    def _safe_action_id(self, action_id: str) -> str | None:
        try:
            return str(UUID(action_id))
        except ValueError:
            return None

    def _path_for(self, action_id: str) -> Path:
        return self.action_dir / f"{action_id}.json"

    @contextmanager
    def _locked_action(self, action_id: str) -> Iterator[ActionRecord | None]:
        safe_id = self._safe_action_id(action_id)
        if safe_id is None or not self._path_for(safe_id).exists():
            yield None
            return
        # Lock a stable sibling: _write replaces the JSON inode. Closing the
        # handle releases the lock; unlinking it could split queued callers.
        with self._path_for(safe_id).with_suffix(".lock").open("a+b") as handle:
            if os.name == "nt":
                import msvcrt
                import time

                handle.seek(0)
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except PermissionError:
                        time.sleep(0.02)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield self.get(safe_id)

    def _write(self, action: ActionRecord) -> ActionRecord:
        # Existing records are mutated only while holding _locked_action.
        previous = self.get(action.action_id)
        origin = previous.status if previous else None
        if action.status not in ALLOWED_TRANSITIONS[origin]:
            raise ValueError(f"invalid action transition: {origin} -> {action.status}")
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
        target = self._path_for(safe_action.action_id)
        handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.action_dir, delete=False)
        try:
            with handle:
                handle.write(safe_action.model_dump_json(indent=2) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(handle.name, target)
        finally:
            Path(handle.name).unlink(missing_ok=True)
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
        if not decision.allowed:
            status = "blocked"
        elif decision.required_approval_level is None:
            status = "approved"
        else:
            status = "proposed"
        action = ActionRecord(
            action_id=str(uuid4()),
            request_id=request_id,
            created_at=now,
            updated_at=now,
            status=status,
            proposer=request.proposer,
            department=request.department,
            action_type=request.action_type,
            target=request.target,
            description=request.description,
            risk=ACTION_RISK.get(request.action_type, "high"),
            decision=decision,
            payload=request.payload,
            result=None,
        )
        action = self._write(action)
        self._audit(
            action=action,
            event_type="action_auto_approved"
            if decision.allowed and decision.required_approval_level is None
            else "action_proposed"
            if decision.allowed
            else "policy_block",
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

    def recent(self, limit: int = 50) -> list[ActionRecord]:
        """Most recently updated actions, newest first, for the live work view."""
        actions = self.list()
        actions.sort(key=lambda action: action.updated_at, reverse=True)
        bounded = max(1, limit)
        return actions[:bounded]

    def approve(self, action_id: str, request: ActionDecisionRequest) -> ActionRecord | None:
        with self._locked_action(action_id) as action:
            return self._approve(action, request) if action else None

    def _approve(self, action: ActionRecord, request: ActionDecisionRequest) -> ActionRecord:
        if action.status != "proposed":
            decision = PolicyDecision(
                allowed=False,
                reason=f"cannot approve action with status {action.status}",
                required_approval_level="human",
            )
            error_action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            self._audit(action=error_action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return error_action
        if request.actor != "human":
            decision = PolicyDecision(
                allowed=False,
                reason="only human can approve external actions in Phase 0E",
                required_approval_level="human",
            )
            error_action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            self._audit(action=error_action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return error_action
        decision = PolicyDecision(allowed=True, reason=request.reason or "approved")
        action = action.model_copy(update={"status": "approved", "decision": decision, "updated_at": datetime.now(UTC)})
        action = self._write(action)
        self._audit(action=action, event_type="action_approved", allowed=True, reason=request.reason or "approved", actor=request.actor)
        return action

    def reject(self, action_id: str, request: ActionDecisionRequest) -> ActionRecord | None:
        with self._locked_action(action_id) as action:
            return self._reject(action, request) if action else None

    def _reject(self, action: ActionRecord, request: ActionDecisionRequest) -> ActionRecord:
        if action.status == "approved" and request.actor != "human":
            reason = "only a human can reject an approved action"
            self._audit(action=action, event_type="policy_block", allowed=False, reason=reason, actor=request.actor)
            raise PermissionError(reason)
        if action.status not in {"proposed", "approved"}:
            decision = PolicyDecision(
                allowed=False,
                reason=f"cannot reject action with status {action.status}",
                required_approval_level="human",
            )
            error_action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            self._audit(action=error_action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return error_action
        action = action.model_copy(update={"status": "rejected", "updated_at": datetime.now(UTC)})
        action = self._write(action)
        self._audit(action=action, event_type="action_rejected", allowed=False, reason=request.reason or "rejected", actor=request.actor)
        return action

    def execute(self, action_id: str, request: ActionExecuteRequest) -> ActionExecuteResponse | None:
        with self._locked_action(action_id) as action:
            return self._execute(action, request) if action else None

    def _execute(self, action: ActionRecord, request: ActionExecuteRequest) -> ActionExecuteResponse:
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
            error_action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            self._audit(action=error_action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return ActionExecuteResponse(action=error_action, output=None)

        if action.action_type == "browser_read" and action.target == "agent-org://local-test-page":
            output = LOCAL_TEST_PAGE_OUTPUT
        elif action.action_type == "browser_read":
            if request.dry_run:
                output = {"dry_run": True, "url": action.target, "executor": "browser-worker"}
            else:
                try:
                    output = self.browser.read_public_url(
                        action.target,
                        include_screenshot=bool(action.payload.get("include_screenshot", False)),
                    )
                except BrowserExecutionError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "web_scrape":
            if request.dry_run:
                output = {"dry_run": True, "url": action.target, "executor": "browser-worker", "mode": "extract"}
            else:
                try:
                    output = self.browser.extract_public_url(
                        action.target,
                        include_screenshot=bool(action.payload.get("include_screenshot", False)),
                    )
                    output = self._clean_scrape_output(output)
                except BrowserExecutionError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "browser_write":
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "url": action.target,
                    "executor": "browser-worker",
                    "action": action.payload.get("action"),
                    "selector": action.payload.get("selector"),
                }
            else:
                try:
                    output = self.browser.write_public_url(action.target, action.payload)
                except BrowserExecutionError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "browser_workflow":
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "url": action.target,
                    "executor": "browser-worker",
                    "step_count": len(action.payload.get("steps", [])) if isinstance(action.payload.get("steps"), list) else 0,
                }
            else:
                try:
                    output = self.browser.workflow_public_url(action.target, action.payload)
                except BrowserExecutionError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "web_search":
            limit = action.payload.get("limit", 5)
            limit = limit if isinstance(limit, int) else 5
            if request.dry_run:
                output = {"dry_run": True, "query": action.target, "executor": "searxng", "limit": limit}
            else:
                try:
                    output = self.search.search_web(action.target, limit=limit)
                except SearchExecutionError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "opportunity_scan":
            max_leads = int(action.payload.get("max_leads", self.settings.discovery_max_leads))
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "topic": action.target,
                    "executor": self.settings.discovery_engine
                    if self.settings.discovery_engine == "local_deep_researcher"
                    else "discovery",
                }
            else:
                try:
                    if self.settings.discovery_engine == "local_deep_researcher":
                        try:
                            output = self.deep_research.scan(
                                topic=action.target,
                                request_id=action.request_id,
                                department=action.department,
                                max_leads=max_leads,
                            )
                        except DeepResearchExecutionError:
                            output = self._run_builtin_discovery(action=action, max_leads=max_leads)
                            output["engine_used"] = "builtin_fallback"
                    else:
                        output = self._run_builtin_discovery(action=action, max_leads=max_leads)
                        output["engine_used"] = "builtin"
                except DiscoveryError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "research_run":
            if request.dry_run:
                output = {"dry_run": True, "topic": action.target, "executor": "grounded_research"}
            else:
                topic_full = action.payload.get("topic_full")
                research_request = (
                    topic_full if isinstance(topic_full, str) and topic_full.strip() else action.target
                )
                # Live run telemetry: every stage event lands in a progress file keyed by
                # the action id, so /v1/research/progress can answer mid-run.
                trace = ResearchTrace(
                    run_id=action.action_id,
                    topic=research_request,
                    sink=ProgressStore(self.settings).write,
                )
                try:
                    acquisition = build_web_acquisition(
                        self.settings, search=self.search, browser=self.browser, trace=trace
                    )
                    report = run_research(
                        research_request,
                        search_fn=acquisition.search_fn,
                        fetch_fn=acquisition.fetch_fn,
                        obstacles_fn=acquisition.obstacles,
                        llm=self.llm or LLMClient(self.settings),
                        settings=self.settings,
                        trace=trace,
                    )
                    output = report_payload(report)
                except Exception as error:  # executor boundary: never let a run crash the API
                    safe_reason = redact_text(str(error))[:240]
                    trace.fail(safe_reason)
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": safe_reason},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=safe_reason,
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": safe_reason})
        elif action.action_type == "daily_assist":
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "task": action.target,
                    "executor": "daily_assistant",
                    "urls": action.payload.get("urls", []),
                    "has_content": bool(action.payload.get("has_content", False)),
                }
            else:
                content_path = str(action.payload.get("content_path") or "")
                clean_payload = self._without_transient_daily_payload(action.payload)
                try:
                    content = self._read_daily_content(content_path) if content_path else None
                    runner = DailyAssistantRunner(
                        settings=self.settings,
                        llm=self.llm or LLMClient(self.settings),
                        browser=self.browser,
                        audit=self.audit,
                    )
                    output = runner.run(
                        task=action.target,
                        content=content,
                        urls=[str(url) for url in action.payload.get("urls", []) if str(url).strip()],
                        tone=str(action.payload.get("tone") or "clear"),
                        request_id=action.request_id,
                        department=action.department,
                    )
                    action = action.model_copy(update={"payload": clean_payload})
                except (DailyAssistantError, OSError) as error:
                    self._delete_daily_content(content_path)
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "payload": clean_payload,
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
                finally:
                    self._delete_daily_content(content_path)
        elif action.action_type == "maintenance_report":
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "report_id": action.payload.get("report", {}).get("report_id", action.action_id),
                    "executor": "maintenance_ledger",
                }
            else:
                try:
                    output = sanitize_maintenance_report(action.payload.get("report", {}))
                except ValueError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "model_eval":
            if request.dry_run:
                output = {
                    "dry_run": True,
                    "executor": "model_eval",
                    "candidates": action.payload.get("candidates", []),
                    "roles": action.payload.get("roles", []),
                }
            else:
                try:
                    runner = ModelEvalRunner(self.settings, self.llm or LLMClient(self.settings))
                    output = runner.run(
                        roles=[str(role) for role in action.payload.get("roles", [])],
                        candidates=[str(model) for model in action.payload.get("candidates", [])],
                        judge_model=action.payload.get("judge_model"),
                        samples_per_task=int(action.payload.get("samples_per_task", 1)),
                        validate_judge=bool(action.payload.get("validate_judge", False)),
                    )
                except ModelEvalError as error:
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": str(error)},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=str(error),
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": str(error)})
        elif action.action_type == "account_create":
            steps = action.payload.get("steps", [])
            steps = steps if isinstance(steps, list) else []
            if request.dry_run:
                human = [s for s in steps if isinstance(s, dict) and s.get("action") == "human"]
                output = {
                    "dry_run": True,
                    "site": action.target,
                    "executor": "browser-worker",
                    "step_count": len(steps),
                    "human_steps": len(human),
                }
            else:
                try:
                    output, new_status = self._run_account_create(action, steps)
                except BrowserExecutionError as error:
                    safe_reason = redact_text(str(error))[:240]
                    failed_action = action.model_copy(
                        update={
                            "status": "failed",
                            "updated_at": datetime.now(UTC),
                            "result": {"error": safe_reason},
                        }
                    )
                    failed_action = self._write(failed_action)
                    self._audit(
                        action=failed_action,
                        event_type="action_failed",
                        allowed=False,
                        reason=safe_reason,
                        actor=request.actor,
                    )
                    return ActionExecuteResponse(action=failed_action, output={"error": safe_reason})
                # account_create owns its terminal status: a CAPTCHA or verification step
                # leaves the action awaiting_human (paused, session kept open) instead of
                # executed; the owner resumes it after solving that one step live.
                updated = action.model_copy(
                    update={
                        "status": new_status,
                        "decision": decision,
                        "updated_at": datetime.now(UTC),
                        "result": output,
                    }
                )
                updated = self._write(updated)
                self._audit(
                    action=updated,
                    event_type="action_awaiting_human" if new_status == "awaiting_human" else "action_executed",
                    allowed=True,
                    reason=decision.reason,
                    actor=request.actor,
                )
                return ActionExecuteResponse(action=updated, output=output)
        else:
            output = {"error": "action executor is not implemented"}
        if request.dry_run:
            output = {"dry_run": True, **output}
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

    def _run_account_create(
        self, action: ActionRecord, steps: list, *, start_index: int = 0, session_id: str | None = None
    ) -> tuple[dict, str]:
        """Drive a human-approved signup as a persistent, pausable browser session.

        The agent fills every field it safely can, resolving any credential by its
        environment-variable name (the ``env_var`` reference, never an inlined secret). When it
        reaches a step it must not automate (a CAPTCHA or an email or SMS verification marked as
        a ``human`` step, or a credential whose env var is not provisioned), it pauses: the
        browser session is kept open, a screenshot is captured so the owner can see exactly what
        to solve, and the action returns ``awaiting_human``. The owner solves that one step live
        and resumes, continuing in the SAME browser context. The agent never solves a CAPTCHA or
        evades a bot check. The resolved secret lives only in the worker call; it is never
        written to the action payload, the result, the audit log, or a prompt.

        Returns ``(result, status)`` where status is ``executed`` or ``awaiting_human``.
        """

        if session_id is None:
            session = self.browser.start_session(action.target)
            session_id = str(session.get("session_id", "")) if isinstance(session, dict) else ""

        batch: list[dict] = []
        pause: dict | None = None
        resume_index = len(steps)
        index = start_index
        while index < len(steps):
            step = steps[index]
            if not isinstance(step, dict):
                index += 1
                continue
            if step.get("action") == "human":
                reason = redact_text(str(step.get("reason") or step.get("note") or "a manual step"))[:240]
                # Resume continues AFTER the step the owner solves live.
                pause = {"kind": "human", "reason": reason}
                resume_index = index + 1
                break
            resolved = {key: step[key] for key in ("action", "selector", "value", "note") if key in step}
            env_var = step.get("env_var")
            if env_var:
                secret_value = os.environ.get(str(env_var))
                if not secret_value:
                    # Resume retries THIS step once the owner provisions the credential.
                    pause = {"kind": "credential", "reason": f"provision the {env_var} credential, then resume"}
                    resume_index = index
                    break
                resolved["action"] = "type"
                resolved["text"] = secret_value
            elif "text" in step:
                resolved["text"] = step["text"]
            batch.append(resolved)
            index += 1

        if batch:
            run_result = self.browser.run_session_steps(session_id, batch)
            # The agent tries the flow with a real browser, which silently passes the common
            # invisible CAPTCHAs (reCAPTCHA v3, Turnstile) with no solving and no evasion. Only
            # when the worker reports an actual interactive challenge does it queue the owner.
            if pause is None and isinstance(run_result, dict) and (
                run_result.get("blocked") or run_result.get("challenge")
            ):
                completed = int(run_result.get("completed_steps", len(batch)) or 0)
                reason = redact_text(
                    str(run_result.get("challenge") or "a CAPTCHA or bot check appeared; solve it in the live session")
                )[:240]
                pause = {"kind": "captcha", "reason": reason}
                resume_index = start_index + max(0, min(completed, len(batch)))

        if pause is not None:
            shot: dict = {}
            if pause["kind"] in {"human", "captcha"}:
                try:
                    shot = self.browser.session_screenshot(session_id)
                except BrowserExecutionError:
                    shot = {}
            # Store only a bounded screenshot marker in the ledger, never the raw image bytes;
            # the live view fetches a fresh screenshot from the still-open session.
            screenshot_mime = str(shot.get("screenshot_mime", "")) if isinstance(shot, dict) else ""
            result = {
                "site": action.target,
                "session_id": session_id,
                "status": "awaiting_human",
                "resume_index": resume_index,
                "pause_kind": pause["kind"],
                "awaiting": pause["reason"],
                "screenshot_available": bool(screenshot_mime),
                "screenshot_mime": screenshot_mime[:64],
                "note": (
                    "I filled what I safely could and paused with the browser open. Solve the one "
                    "step above (CAPTCHA or verification) in the live session, then resume; I continue "
                    "in the same context. I do not solve CAPTCHAs or evade bot checks."
                ),
            }
            return result, "awaiting_human"

        # No pause left: finish and release the session.
        try:
            self.browser.close_session(session_id)
        except BrowserExecutionError:
            pass
        return (
            {
                "site": action.target,
                "session_id": session_id,
                "status": "completed",
                "filled_steps": len(steps),
                "note": "All configured fields were submitted; review the new account before relying on it.",
            },
            "executed",
        )

    def resume(self, action_id: str, request: ActionDecisionRequest) -> ActionExecuteResponse | None:
        """Continue a paused signup after the owner solved a CAPTCHA or verification live.

        Only an ``awaiting_human`` account_create can resume, and only with the human-approval
        token (enforced at the route). It re-enters the same browser session at the stored
        cursor and either finishes or pauses again at the next human step.
        """

        # A queued resume must not consume a later pause in the same session.
        observed = self.get(action_id)
        if observed is None:
            return None
        with self._locked_action(action_id) as action:
            if action is None:
                return None
            return self._resume(action, request, changed=action != observed)

    def _resume(
        self, action: ActionRecord, request: ActionDecisionRequest, *, changed: bool
    ) -> ActionExecuteResponse:
        if changed or action.action_type != "account_create" or action.status != "awaiting_human":
            decision = PolicyDecision(
                allowed=False,
                reason="action changed before resume" if changed else f"cannot resume action with status {action.status}",
                required_approval_level="human",
            )
            error_action = action.model_copy(update={"decision": decision, "updated_at": datetime.now(UTC)})
            self._audit(action=error_action, event_type="policy_block", allowed=False, reason=decision.reason, actor=request.actor)
            return ActionExecuteResponse(action=error_action, output=None)

        steps = action.payload.get("steps", [])
        steps = steps if isinstance(steps, list) else []
        prior = action.result if isinstance(action.result, dict) else {}
        session_id = str(prior.get("session_id", "")) or None
        start_index = int(prior.get("resume_index", 0) or 0)
        try:
            output, new_status = self._run_account_create(
                action, steps, start_index=start_index, session_id=session_id
            )
        except BrowserExecutionError as error:
            safe_reason = redact_text(str(error))[:240]
            failed_action = action.model_copy(
                update={"status": "failed", "updated_at": datetime.now(UTC), "result": {"error": safe_reason}}
            )
            failed_action = self._write(failed_action)
            self._audit(action=failed_action, event_type="action_failed", allowed=False, reason=safe_reason, actor=request.actor)
            return ActionExecuteResponse(action=failed_action, output={"error": safe_reason})

        decision = PolicyDecision(allowed=True, reason=request.reason or "resumed after live human step")
        updated = action.model_copy(
            update={"status": new_status, "decision": decision, "updated_at": datetime.now(UTC), "result": output}
        )
        updated = self._write(updated)
        self._audit(
            action=updated,
            event_type="action_awaiting_human" if new_status == "awaiting_human" else "action_executed",
            allowed=True,
            reason=decision.reason,
            actor=request.actor,
        )
        return ActionExecuteResponse(action=updated, output=output)

    def _read_daily_content(self, content_path: str) -> str | None:
        path = self._daily_content_path(content_path)
        if path is None:
            raise OSError("daily assistant content path is invalid")
        if not path.exists():
            raise OSError("daily assistant transient content is missing")
        text = path.read_text(encoding="utf-8")
        if len(text) > self.settings.daily_content_max_chars:
            raise OSError("daily assistant pasted content is too large")
        return text

    def _delete_daily_content(self, content_path: str) -> None:
        path = self._daily_content_path(content_path)
        if path is not None:
            path.unlink(missing_ok=True)

    def _daily_content_path(self, content_path: str) -> Path | None:
        if not content_path:
            return None
        try:
            root = self.settings.daily_input_dir.resolve()
            path = Path(content_path).resolve()
        except OSError:
            return None
        if root != path and root not in path.parents:
            return None
        return path

    def _without_transient_daily_payload(self, payload: dict) -> dict:
        clean_payload = dict(payload)
        clean_payload.pop("content_path", None)
        clean_payload.pop("content_sample", None)
        return clean_payload

    def _run_builtin_discovery(self, *, action: ActionRecord, max_leads: int) -> dict:
        runner = DiscoveryRunner(
            self.settings,
            self.llm or LLMClient(self.settings),
            self.search,
            self.audit,
        )
        return runner.run(
            topic=action.target,
            request_id=action.request_id,
            department=action.department,
            max_leads=max_leads,
        )

    def _clean_scrape_output(self, output: dict) -> dict:
        markdown = str(output.get("markdown") or output.get("text") or "")
        if self.llm is None or self.settings.model_mode == "stub":
            return {
                **output,
                "markdown": markdown[: self.settings.extract_clean_markdown_max_chars],
                "model_used": "none",
            }
        try:
            result = self.llm.complete(
                system=(
                    "You clean rendered webpage extraction into concise markdown. "
                    "Preserve facts, headings, and useful links. Do not add facts."
                ),
                prompt=markdown[:12_000],
                model=self.settings.default_model,
            )
            clean_markdown = result.content.strip() or markdown
            return {
                **output,
                "markdown": clean_markdown[: self.settings.extract_clean_markdown_max_chars],
                "model_used": result.model_used,
            }
        except Exception:
            return {
                **output,
                "markdown": markdown[: self.settings.extract_clean_markdown_max_chars],
                "model_used": "none",
            }
