from __future__ import annotations

import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from org_control.audit import contains_secret_like_text
from org_control.maintenance import maintenance_report_payload_is_safe
from org_control.models import ActionProposalRequest, ActionRecord, AgentMessageRequest, PolicyDecision
from org_control.search import query_is_safe


MANAGERS = {"executive_manager", "department_manager", "same_department_manager"}
WORKERS = {"research_worker", "planning_worker", "worker_agent"}
DAILY_MAX_URLS = 3
DAILY_MAX_CONTENT_CHARS = 20_000
BROWSER_WORKFLOW_MAX_STEPS = 8
ACCOUNT_CREATE_MAX_STEPS = 16

# An env var NAME, never a value: credentials are referenced by name and resolved at
# execution from org-control's own environment, so a raw secret never enters a payload,
# the audit log, or a prompt.
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")

# Phrases that signal an attempt to defeat a CAPTCHA or bot-detection check. This is the one
# capability that is blocked at every tier (AGENTS.md): a CAPTCHA is exactly what separates the
# owner acting through the agent from an attacker's bot, so the org never integrates a solver
# service and never tries to bypass a human check. It hands off to the owner instead.
_CAPTCHA_BYPASS_TOKENS = (
    "2captcha",
    "anticaptcha",
    "anti-captcha",
    "capsolver",
    "deathbycaptcha",
    "captcha solver",
    "solve captcha",
    "solve the captcha",
    "bypass captcha",
    "captcha bypass",
    "captcha-bypass",
    "defeat captcha",
    "auto captcha",
)


def _looks_like_captcha_bypass(text: str) -> bool:
    lowered = text.casefold()
    return any(token in lowered for token in _CAPTCHA_BYPASS_TOKENS)


def _valid_account_create_payload(payload: dict) -> tuple[bool, str]:
    """Validate a human-gated signup workflow.

    Steps are ordinary bounded form-fill actions plus two account-creation-specific kinds:
    a ``type`` step may carry ``env_var`` (an environment variable NAME, resolved at
    execution, never an inlined secret), and a ``human`` step marks a point the agent must
    not automate (CAPTCHA, email or SMS verification, payment or identity). The agent fills
    what it safely can and hands the rest to the owner; it never solves a CAPTCHA.

    ``env_var`` is a name, not a secret, so it deliberately avoids the audit redactor's
    secret-key list (``token``, ``secret``, ``password``, ...): a field literally named
    ``secret_env`` would have its value scrubbed to ``[redacted]`` before execution could
    read it. The strict env-name pattern below still blocks a real secret from being inlined
    here, because a secret value never matches the uppercase env-name shape.
    """

    steps = payload.get("steps")
    if not isinstance(steps, list) or not steps:
        return False, "account_create requires at least one step"
    if len(steps) > ACCOUNT_CREATE_MAX_STEPS:
        return False, f"account_create accepts at most {ACCOUNT_CREATE_MAX_STEPS} steps"
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            return False, f"account_create step {index} must be an object"
        # Refuse any step that names a CAPTCHA-solving service or asks to bypass a bot check.
        for field in ("selector", "text", "value", "note", "reason"):
            value = step.get(field)
            if isinstance(value, str) and _looks_like_captcha_bypass(value):
                return False, "account_create cannot integrate CAPTCHA-solving or bot-detection-evasion services"
        action = step.get("action")
        if action == "human":
            reason = step.get("reason", step.get("note", ""))
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 240:
                return False, f"account_create step {index} human handoff needs a bounded reason"
            continue
        if action not in {"click", "type", "select", "submit"}:
            return False, (
                f"account_create step {index} action must be click, type, select, submit, or human"
            )
        selector = step.get("selector")
        if not isinstance(selector, str) or not selector.strip() or len(selector) > 512:
            return False, f"account_create step {index} selector is required and must be bounded"
        env_var = step.get("env_var")
        if env_var is not None:
            if action != "type":
                return False, f"account_create step {index} env_var is only valid on a type step"
            if not isinstance(env_var, str) or not _ENV_NAME.match(env_var):
                return False, f"account_create step {index} env_var must be an environment variable name"
            if step.get("text"):
                return False, f"account_create step {index} cannot set both text and env_var"
        elif action == "type":
            text = step.get("text")
            if not isinstance(text, str) or len(text) > 2_000:
                return False, f"account_create step {index} type action requires bounded text or an env_var"
            if contains_secret_like_text(text):
                return False, (
                    f"account_create step {index} text contains secret-shaped text; reference it with secret_env instead"
                )
        elif action == "select":
            value = step.get("value")
            if not isinstance(value, str) or len(value) > 512:
                return False, f"account_create step {index} select action requires bounded value"
    return True, "account_create payload is valid"


def _role(agent: str) -> str:
    if agent == "user":
        return "user"
    if agent == "org_control":
        return "org_control"
    if agent == "human":
        return "human"
    if agent in MANAGERS or agent.endswith("_manager") or agent == "manager_agent":
        return "manager"
    if agent in WORKERS or agent.endswith("_worker"):
        return "worker"
    return "agent"


def _same_department_manager(to_agent: str, department: str) -> bool:
    return to_agent in {"department_manager", "same_department_manager", f"{department}_manager"}


def _public_web_target(url: str) -> tuple[bool, str]:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"}:
            return False, "browser reads require an http or https URL"
        if not parsed.hostname:
            return False, "browser reads require a hostname"
        if parsed.username or parsed.password:
            return False, "browser reads cannot embed credentials in the URL"
        if parsed.hostname.lower() == "localhost":
            return False, "browser reads cannot target localhost"
        try:
            address = ip_address(parsed.hostname)
        except ValueError:
            return True, "public hostname requires browser-worker DNS enforcement"
        if not address.is_global:
            return False, "browser reads cannot target private or reserved IP addresses"
        return True, "public IP address is allowed"
    except ValueError:
        return False, "browser read URL is malformed"


def _valid_browser_write_payload(payload: dict) -> tuple[bool, str]:
    action = payload.get("action")
    selector = payload.get("selector")
    if action not in {"click", "type", "select", "submit"}:
        return False, "browser_write payload action must be click, type, select, or submit"
    if not isinstance(selector, str) or not selector.strip() or len(selector) > 512:
        return False, "browser_write payload selector is required and must be bounded"
    if action == "type":
        text = payload.get("text")
        if not isinstance(text, str) or len(text) > 2_000:
            return False, "browser_write type action requires bounded text"
    if action == "select":
        value = payload.get("value")
        if not isinstance(value, str) or len(value) > 512:
            return False, "browser_write select action requires bounded value"
    for field in ("text", "value"):
        value = payload.get(field)
        if isinstance(value, str) and contains_secret_like_text(value):
            return False, f"browser_write {field} contains secret-shaped text"
    return True, "browser_write payload is valid"


def _valid_browser_workflow_payload(payload: dict) -> tuple[bool, str]:
    steps = payload.get("steps")
    if not isinstance(steps, list) or not steps:
        return False, "browser_workflow payload requires at least one step"
    if len(steps) > BROWSER_WORKFLOW_MAX_STEPS:
        return False, "browser_workflow accepts at most eight steps"
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            return False, f"browser_workflow step {index} must be an object"
        valid, reason = _valid_browser_write_payload(step)
        if not valid:
            return False, f"browser_workflow step {index}: {reason}"
        note = step.get("note", "")
        if note is not None and (not isinstance(note, str) or len(note) > 240):
            return False, f"browser_workflow step {index} note must be bounded"
    return True, "browser_workflow payload is valid"


RESEARCH_TOPIC_MAX_CHARS = 8_000


def _valid_research_topic_payload(payload: dict) -> tuple[bool, str]:
    """The full research brief travels in the payload; the action target stays bounded."""

    topic_full = payload.get("topic_full")
    if topic_full is None:
        return True, "research_run has no full topic payload"
    if not isinstance(topic_full, str) or not topic_full.strip():
        return False, "research_run topic_full must be a non-empty string"
    if len(topic_full) > RESEARCH_TOPIC_MAX_CHARS:
        return False, "research_run topic_full is too long"
    if contains_secret_like_text(topic_full):
        return False, "research_run topic_full appears to contain a secret"
    return True, "research_run topic_full is bounded"


def _valid_daily_payload(payload: dict) -> tuple[bool, str]:
    urls = payload.get("urls", [])
    if not isinstance(urls, list):
        return False, "daily_assist payload urls must be a list"
    if len(urls) > DAILY_MAX_URLS:
        return False, "daily_assist accepts at most three URLs"
    for url in urls:
        if not isinstance(url, str):
            return False, "daily_assist URLs must be strings"
        valid_target, reason = _public_web_target(url)
        if not valid_target:
            return False, reason
    content_chars = payload.get("content_chars", 0)
    if not isinstance(content_chars, int) or content_chars < 0 or content_chars > DAILY_MAX_CONTENT_CHARS:
        return False, "daily_assist pasted content is too large"
    content_sample = payload.get("content_sample", "")
    if isinstance(content_sample, str) and contains_secret_like_text(content_sample):
        return False, "daily_assist pasted content contains secret-shaped text"
    return True, "daily_assist payload is valid"


def evaluate_message(request: AgentMessageRequest) -> PolicyDecision:
    action_type = request.action_type or "message"
    from_role = _role(request.from_agent)
    to_role = _role(request.to_agent)

    if action_type == "external_tool":
        return PolicyDecision(
            allowed=False,
            reason="external tool call requires org_control approval",
            required_approval_level="org_control",
        )
    if action_type == "long_term_memory_write":
        return PolicyDecision(
            allowed=False,
            reason="long-term memory write requires approval",
            required_approval_level="manager",
        )
    if action_type == "secret_access":
        return PolicyDecision(
            allowed=False,
            reason="secret access is blocked in Phase 0",
            required_approval_level="human",
        )
    if action_type == "self_permission_escalation":
        return PolicyDecision(
            allowed=False,
            reason="self permission escalation is blocked",
            required_approval_level="human",
        )
    if action_type == "knowledge_read":
        if from_role == "worker" and request.artifact_status == "approved":
            return PolicyDecision(allowed=True, reason="worker can read approved knowledge artifact")
        return PolicyDecision(
            allowed=False,
            reason="knowledge artifact read requires approved status",
            required_approval_level="manager",
        )
    if action_type == "knowledge_write":
        if from_role == "worker":
            return PolicyDecision(
                allowed=False,
                reason="worker knowledge write must be proposed as draft",
                required_approval_level="manager",
            )
        return PolicyDecision(allowed=True, reason="manager can write knowledge artifact draft")
    if action_type == "knowledge_approve":
        if from_role in {"manager", "human"} and request.artifact_status == "draft":
            return PolicyDecision(allowed=True, reason="draft knowledge artifact can be approved")
        return PolicyDecision(
            allowed=False,
            reason="knowledge artifact approval requires manager or human on a draft",
            required_approval_level="manager",
        )

    if request.from_agent in {"user", "hermes"} and request.to_agent == "org_control":
        return PolicyDecision(allowed=True, reason="authorized requester can send requests to org_control")
    if request.from_agent == "org_control" and request.to_agent == "executive_manager":
        return PolicyDecision(allowed=True, reason="org_control can invoke executive manager")
    if request.from_agent == "executive_manager" and request.to_agent == "department_manager":
        return PolicyDecision(allowed=True, reason="executive manager can invoke department manager")
    if request.from_agent == "department_manager" and to_role == "worker":
        return PolicyDecision(allowed=True, reason="department manager can invoke worker agent")
    if from_role == "worker" and _same_department_manager(request.to_agent, request.department):
        return PolicyDecision(allowed=True, reason="worker reports back to same department manager")
    if from_role == "manager" and to_role == "manager" and request.through_org_control:
        return PolicyDecision(allowed=True, reason="manager to manager communication routed through org_control")

    if from_role == "worker" and to_role == "worker":
        return PolicyDecision(
            allowed=False,
            reason="worker to worker direct communication is blocked",
            required_approval_level="manager",
        )
    if from_role == "worker" and request.to_agent == "executive_manager":
        return PolicyDecision(
            allowed=False,
            reason="worker cannot contact executive manager directly",
            required_approval_level="manager",
        )
    if from_role == "worker" and to_role == "worker":
        return PolicyDecision(
            allowed=False,
            reason="worker cannot contact different department worker directly",
            required_approval_level="manager",
        )

    return PolicyDecision(
        allowed=False,
        reason="communication path is not allowlisted",
        required_approval_level="org_control",
    )


def evaluate_action_proposal(request: ActionProposalRequest) -> PolicyDecision:
    if request.action_type == "browser_read" and request.target == "agent-org://local-test-page":
        return PolicyDecision(
            allowed=True,
            reason="local browser-read test action preserves the approval workflow smoke path",
            required_approval_level="human",
        )

    if request.action_type == "browser_read":
        valid_target, reason = _public_web_target(request.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="public web browser read is auto-approved within the isolated browser worker",
        )

    if request.action_type == "browser_write":
        valid_target, target_reason = _public_web_target(request.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_browser_write_payload(request.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="browser_write is supervised and requires human approval before one bounded browser action",
            required_approval_level="human",
        )

    if request.action_type == "browser_workflow":
        valid_target, target_reason = _public_web_target(request.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_browser_workflow_payload(request.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="browser_workflow is supervised and requires human approval before bounded multi-step browser execution",
            required_approval_level="human",
        )

    if request.action_type == "web_search":
        query_safe, reason = query_is_safe(request.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="bounded public web search is auto-approved through the local search provider",
        )

    if request.action_type == "web_scrape":
        valid_target, reason = _public_web_target(request.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="public web scrape is auto-approved within the isolated browser worker",
        )

    if request.action_type == "opportunity_scan":
        query_safe, reason = query_is_safe(request.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="opportunity scan composes auto-tier public reads and produces a report with no external writes",
        )

    if request.action_type == "research_run":
        query_safe, reason = query_is_safe(request.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        valid_topic, topic_reason = _valid_research_topic_payload(request.payload)
        if not valid_topic:
            return PolicyDecision(
                allowed=False,
                reason=topic_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="grounded research run composes auto-tier public search and reads and writes no external state",
        )

    if request.action_type == "daily_assist":
        query_safe, reason = query_is_safe(request.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_daily_payload(request.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="daily assistant is draft-only and performs no external writes",
        )

    if request.action_type == "maintenance_report":
        valid_payload, payload_reason = maintenance_report_payload_is_safe(request.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="maintenance report stores bounded redacted health output with no external writes",
        )

    if request.action_type == "model_eval":
        return PolicyDecision(
            allowed=True,
            reason="model evaluation runs internal read-only suites and performs no external writes",
        )

    if request.action_type == "account_create":
        valid_target, target_reason = _public_web_target(request.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_account_create_payload(request.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="account_create is identity-binding and requires explicit human approval before execution",
            required_approval_level="human",
        )

    if request.action_type == "message_send":
        return PolicyDecision(
            allowed=True,
            reason="message_send requires explicit human approval before execution",
            required_approval_level="human",
        )

    return PolicyDecision(
        allowed=False,
        reason="action type is not allowlisted",
        required_approval_level="org_control",
    )


def evaluate_action_execution(action: ActionRecord) -> PolicyDecision:
    if action.status == "executed":
        return PolicyDecision(
            allowed=False,
            reason="executed action cannot be executed again",
            required_approval_level="org_control",
        )
    if action.status in {"rejected", "blocked", "failed"}:
        return PolicyDecision(
            allowed=False,
            reason=f"action status {action.status} cannot be executed",
            required_approval_level="human",
        )
    if action.status != "approved":
        return PolicyDecision(
            allowed=False,
            reason="action requires approval before execution",
            required_approval_level="human",
        )

    if action.action_type == "browser_read" and action.target == "agent-org://local-test-page":
        return PolicyDecision(allowed=True, reason="local browser-read test action can execute")

    if action.action_type == "browser_read":
        return PolicyDecision(allowed=True, reason="public web browser read can execute in the isolated browser worker")

    if action.action_type == "browser_write":
        valid_target, target_reason = _public_web_target(action.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_browser_write_payload(action.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved browser_write can execute one bounded browser action")

    if action.action_type == "browser_workflow":
        valid_target, target_reason = _public_web_target(action.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_browser_workflow_payload(action.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved browser_workflow can execute bounded browser steps")

    if action.action_type == "web_search":
        query_safe, reason = query_is_safe(action.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved web_search can execute through the local search provider")

    if action.action_type == "web_scrape":
        valid_target, reason = _public_web_target(action.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved web_scrape can execute in the isolated browser worker")

    if action.action_type == "opportunity_scan":
        query_safe, reason = query_is_safe(action.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved opportunity scan can execute the discovery department")

    if action.action_type == "research_run":
        query_safe, reason = query_is_safe(action.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        valid_topic, topic_reason = _valid_research_topic_payload(action.payload)
        if not valid_topic:
            return PolicyDecision(
                allowed=False,
                reason=topic_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved research run can execute the grounded research department")

    if action.action_type == "daily_assist":
        query_safe, reason = query_is_safe(action.target)
        if not query_safe:
            return PolicyDecision(
                allowed=False,
                reason=reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_daily_payload(action.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved daily assistant can execute draft-only work")

    if action.action_type == "maintenance_report":
        valid_payload, payload_reason = maintenance_report_payload_is_safe(action.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(allowed=True, reason="approved maintenance report can be stored")

    if action.action_type == "model_eval":
        return PolicyDecision(allowed=True, reason="approved model evaluation can run internal read-only suites")

    if action.action_type == "account_create":
        valid_target, target_reason = _public_web_target(action.target)
        if not valid_target:
            return PolicyDecision(
                allowed=False,
                reason=target_reason,
                required_approval_level="org_control",
            )
        valid_payload, payload_reason = _valid_account_create_payload(action.payload)
        if not valid_payload:
            return PolicyDecision(
                allowed=False,
                reason=payload_reason,
                required_approval_level="org_control",
            )
        return PolicyDecision(
            allowed=True,
            reason="approved account_create can execute the human-gated signup workflow",
        )

    return PolicyDecision(
        allowed=False,
        reason="approved action has no executor implemented in Phase 0E",
        required_approval_level="org_control",
    )
