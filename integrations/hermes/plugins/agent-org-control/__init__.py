from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any
from uuid import UUID


DEFAULT_ORG_CONTROL_URL = "http://127.0.0.1:8000"
TOKEN_HEADER = "X-Agent-Org-Token"
HUMAN_TOKEN_HEADER = "X-Agent-Org-Human-Token"
SAFE_ERROR_LIMIT = 240
SAFE_BROWSE_TITLE_LIMIT = 160
SAFE_BROWSE_TEXT_LIMIT = 2800
SAFE_BROWSE_URL_LIMIT = 512
SAFE_EXTRACT_MARKDOWN_LIMIT = 3600
SAFE_EXTRACT_LINK_LIMIT = 5
SAFE_SEARCH_QUERY_LIMIT = 300
SAFE_SEARCH_SNIPPET_LIMIT = 500
SAFE_DAILY_TEXT_LIMIT = 1800
SAFE_DAILY_LIST_LIMIT = 5
SAFE_MAINTENANCE_TEXT_LIMIT = 1200
SAFE_MAINTENANCE_LIST_LIMIT = 5
SAFE_WORKFLOW_TEXT_LIMIT = 1400
SAFE_WORKFLOW_STEP_LIMIT = 8
SAFE_RESEARCH_TOPIC_LIMIT = 8000
SAFE_RESEARCH_RECORD_LIMIT = 10
SAFE_RESEARCH_FIELD_LIMIT = 30
SAFE_RESEARCH_VALUE_LIMIT = 300
SAFE_RESEARCH_NOTE_LIMIT = 280
SAFE_RESEARCH_LIST_LIMIT = 8
# A grounded run on the local 8 GB workhorse measured ~17 minutes; quality over speed. The run
# now executes as a durable background job (Slice 3B), so the plugin polls short status calls
# instead of holding one ~17 minute socket: the run survives an org-control restart and no single
# request can time out. RESEARCH_TIMEOUT_SECONDS is the overall poll budget.
RESEARCH_TIMEOUT_SECONDS = 1800.0
RESEARCH_POLL_INTERVAL_SECONDS = 5.0
RESEARCH_HTTP_TIMEOUT_SECONDS = 60.0
# A transient status-poll blip must not abort a run whose durable job is still going.
RESEARCH_POLL_MAX_FAILURES = 5
SECRET_PATTERNS = [
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}\b"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password|credential|client[_-]?secret)\s*[:=]\s*['\"]?[^'\"\s]+"),
    re.compile(r"(?i)\b(?:postgres|postgresql|mysql|mongodb|redis)://[^@\s]+@[^'\"]+"),
]


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _redact(text: str) -> str:
    safe = text
    for pattern in SECRET_PATTERNS:
        safe = pattern.sub("[redacted]", safe)
    return safe


def _safe_error(error: Exception) -> str:
    message = _redact(str(error))
    if len(message) <= SAFE_ERROR_LIMIT:
        return message
    return f"{message[: SAFE_ERROR_LIMIT - 3]}..."


def _bounded_safe_text(value: Any, limit: int, *, single_line: bool = False) -> str:
    safe = _redact(str(value or ""))
    safe = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", safe)
    if single_line:
        safe = re.sub(r"\s+", " ", safe)
    else:
        safe = safe.replace("\r\n", "\n").replace("\r", "\n")
    safe = safe.strip()
    if len(safe) <= limit:
        return safe
    return f"{safe[: limit - 3]}..."


def _org_control_url() -> str:
    return _env("AGENT_ORG_CONTROL_URL", DEFAULT_ORG_CONTROL_URL).rstrip("/")


def _timeout_seconds() -> float:
    # Cap allows research-shaped free-form requests, which org-control may autoroute through
    # the slow grounded pipeline, to finish; the default stays snappy for ordinary commands.
    raw_value = _env("AGENT_ORG_CONTROL_TIMEOUT_SECONDS", "30")
    try:
        return max(1.0, min(float(raw_value), 1800.0))
    except ValueError:
        return 30.0


def _safe_worker(worker: dict[str, Any]) -> dict[str, str]:
    return {
        "agent": str(worker.get("agent", "")),
        "content": str(worker.get("content", "")),
        "model_used": str(worker.get("model_used", "")),
    }


def _safe_policy(decision: dict[str, Any]) -> dict[str, Any]:
    return {
        "allowed": bool(decision.get("allowed", False)),
        "reason": str(decision.get("reason", "")),
        "required_approval_level": decision.get("required_approval_level"),
    }


def _safe_org_response(data: dict[str, Any]) -> dict[str, Any]:
    workers = data.get("workers")
    decisions = data.get("policy_decisions")
    return {
        "request_id": str(data.get("request_id", "")),
        "final_response": str(data.get("final_response", "")),
        "manager": str(data.get("manager", "")),
        "workers": [_safe_worker(item) for item in workers if isinstance(item, dict)] if isinstance(workers, list) else [],
        "policy_decisions": (
            [_safe_policy(item) for item in decisions if isinstance(item, dict)] if isinstance(decisions, list) else []
        ),
    }


def _http_call(
    method: str,
    url: str,
    payload: dict | None = None,
    extra_headers: dict | None = None,
    timeout: float | None = None,
) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    token = _env("AGENT_ORG_CONTROL_TOKEN")
    if token:
        headers[TOKEN_HEADER] = token
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout or _timeout_seconds()) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"org-control returned HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"org-control is unreachable: {_safe_error(error)}") from error


def _post_org_request(message: str, department: str | None = None, source: str | None = None) -> dict[str, Any]:
    clean_message = message.strip()
    if not clean_message:
        raise ValueError("usage: /org <request>")

    payload = {
        "message": clean_message,
        "department": (department or _env("AGENT_ORG_CONTROL_DEPARTMENT", "phase0")).strip() or "phase0",
        "requester": "hermes",
        "source": (source or _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram")).strip() or "hermes_telegram",
    }
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    token = _env("AGENT_ORG_CONTROL_TOKEN")
    if token:
        headers[TOKEN_HEADER] = token

    request = urllib.request.Request(
        f"{_org_control_url()}/v1/org/request",
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_timeout_seconds()) as response:
            response_body = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"org-control rejected the request with HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"org-control is unreachable: {_safe_error(error)}") from error

    return _safe_org_response(json.loads(response_body))


def _format_response(data: dict[str, Any]) -> str:
    lines = [
        f"request_id: {data.get('request_id', '')}",
        f"manager: {data.get('manager', '')}",
    ]
    workers = data.get("workers", [])
    if workers:
        lines.append("workers:")
        for worker in workers:
            agent = worker.get("agent", "")
            content = str(worker.get("content", "")).strip()
            if len(content) > 400:
                content = f"{content[:397]}..."
            lines.append(f"- {agent}: {content}")
    lines.append("")
    lines.append(str(data.get("final_response", "")).strip())
    return "\n".join(lines).strip()


def _format_action_line(action: dict[str, Any]) -> str:
    short_id = str(action.get("action_id", ""))[:8]
    action_type = str(action.get("action_type", ""))
    target = str(action.get("target", ""))
    if len(target) > 50:
        target = f"{target[:47]}..."
    description = str(action.get("description", "")).strip()
    if len(description) > 80:
        description = f"{description[:77]}..."
    return f"[{short_id}] {action_type} {target}\n  {description}"


def _handle_org_propose(args: str) -> str:
    parts = args.split(None, 2)
    if len(parts) < 3:
        return "usage: /org propose <action_type> <target> <description>"
    action_type, target, description = parts
    try:
        action = _http_call(
            "POST",
            f"{_org_control_url()}/v1/actions/propose",
            payload={
                "action_type": action_type,
                "target": target,
                "description": description,
                "risk": "low" if action_type == "browser_read" else "medium",
            },
        )
        decision = action.get("decision") or {}
        if not decision.get("allowed", False):
            return f"proposal blocked: {decision.get('reason', 'unknown')}"
        short_id = str(action.get("action_id", ""))[:8]
        full_id = str(action.get("action_id", ""))
        return f"proposed [{short_id}] {action_type} {target}\nstatus: {action.get('status')}\nuse /org approve {full_id} to execute"
    except Exception as error:
        return f"propose failed: {_safe_error(error)}"


def _safe_browse_response(action: dict[str, Any], output: dict[str, Any] | None = None) -> dict[str, Any]:
    decision = action.get("decision") if isinstance(action.get("decision"), dict) else {}
    safe_output = None
    if output is not None:
        final_url = output.get("final_url") or output.get("url") or action.get("target", "")
        safe_output = {
            "title": _bounded_safe_text(output.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
            "text": _bounded_safe_text(output.get("text", ""), SAFE_BROWSE_TEXT_LIMIT),
            "final_url": _bounded_safe_text(final_url, SAFE_BROWSE_URL_LIMIT, single_line=True),
            "error": _bounded_safe_text(output.get("error", ""), SAFE_ERROR_LIMIT, single_line=True),
        }
    return {
        "action_id": _bounded_safe_text(action.get("action_id", ""), 64, single_line=True),
        "request_id": _bounded_safe_text(action.get("request_id", ""), 64, single_line=True),
        "status": _bounded_safe_text(action.get("status", ""), 32, single_line=True),
        "decision": {
            "allowed": bool(decision.get("allowed", False)),
            "reason": _bounded_safe_text(decision.get("reason", ""), SAFE_ERROR_LIMIT, single_line=True),
            "required_approval_level": _bounded_safe_text(
                decision.get("required_approval_level", ""), 64, single_line=True
            )
            or None,
        },
        "output": safe_output,
    }


def _browse_via_org_control(url: str) -> dict[str, Any]:
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("usage: /org browse <url>")
    action = _http_call(
        "POST",
        f"{_org_control_url()}/v1/actions/propose",
        payload={
            "action_type": "browser_read",
            "target": clean_url,
            "description": "Read this URL through org-control.",
            "risk": "low",
            "proposer": "hermes",
            "department": _env("AGENT_ORG_CONTROL_DEPARTMENT", "phase0") or "phase0",
        },
    )
    if action.get("status") != "approved":
        return _safe_browse_response(action)

    action_id = _validate_action_id(str(action.get("action_id", "")))
    if not action_id:
        raise RuntimeError("org-control returned an invalid action ID")
    result = _http_call(
        "POST",
        f"{_org_control_url()}/v1/actions/{action_id}/execute",
        payload={"actor": "hermes"},
    )
    executed_action = result.get("action") if isinstance(result.get("action"), dict) else action
    output = result.get("output") if isinstance(result.get("output"), dict) else None
    return _safe_browse_response(executed_action, output)


def _format_browse_response(data: dict[str, Any]) -> str:
    decision = data.get("decision") if isinstance(data.get("decision"), dict) else {}
    status = str(data.get("status", ""))
    reason = str(decision.get("reason", "")).strip() or "unknown"
    if status == "blocked" or not decision.get("allowed", False):
        return f"browse blocked: {reason}"

    output = data.get("output")
    if isinstance(output, dict):
        if output.get("error"):
            return f"browse failed: {output['error']}"
        action_id = str(data.get("action_id", ""))
        request_id = str(data.get("request_id", ""))
        lines = [
            f"executed [{action_id[:8]}]",
            f"request_id: {request_id}",
            f"title: {output.get('title', '')}",
            f"final_url: {output.get('final_url', '')}",
            "",
            str(output.get("text", "")),
        ]
        return "\n".join(lines).strip()

    action_id = str(data.get("action_id", ""))
    short_id = action_id[:8]
    return (
        f"browse proposed [{short_id}]\n"
        f"status: {status or 'unknown'}\n"
        f"policy: {reason}\n"
        f"use /org approve {action_id} to execute"
    )


def _handle_org_browse(args: str) -> str:
    try:
        return _format_browse_response(_browse_via_org_control(args))
    except Exception as error:
        return f"browse failed: {_safe_error(error)}"


def _safe_extract_response(data: dict[str, Any]) -> dict[str, Any]:
    raw_links = data.get("links") if isinstance(data.get("links"), list) else []
    links = []
    for raw_link in raw_links[:SAFE_EXTRACT_LINK_LIMIT]:
        if not isinstance(raw_link, dict):
            continue
        links.append(
            {
                "text": _bounded_safe_text(raw_link.get("text", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
                "url": _bounded_safe_text(raw_link.get("url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
            }
        )
    return {
        "request_id": _bounded_safe_text(data.get("request_id", ""), 64, single_line=True),
        "action_id": _bounded_safe_text(data.get("action_id", ""), 64, single_line=True),
        "title": _bounded_safe_text(data.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
        "final_url": _bounded_safe_text(data.get("final_url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
        "markdown": _bounded_safe_text(data.get("markdown", ""), SAFE_EXTRACT_MARKDOWN_LIMIT),
        "text": _bounded_safe_text(data.get("text", ""), SAFE_BROWSE_TEXT_LIMIT),
        "model_used": _bounded_safe_text(data.get("model_used", ""), 120, single_line=True),
        "links": links,
        "truncated": bool(data.get("truncated", False)),
    }


def _extract_via_org_control(url: str) -> dict[str, Any]:
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("usage: /org extract <url>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/browser/extract",
        payload={
            "url": clean_url,
            "department": _env("AGENT_ORG_CONTROL_DEPARTMENT", "phase0") or "phase0",
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
        },
    )
    return _safe_extract_response(data)


def _format_extract_response(data: dict[str, Any]) -> str:
    lines = [
        f"executed [{str(data.get('action_id', ''))[:8]}]",
        f"request_id: {data.get('request_id', '')}",
        f"title: {data.get('title', '')}",
        f"final_url: {data.get('final_url', '')}",
    ]
    model_used = str(data.get("model_used", "")).strip()
    if model_used and model_used != "none":
        lines.append(f"model: {model_used}")
    links = data.get("links") if isinstance(data.get("links"), list) else []
    if links:
        lines.append("links:")
        for link in links:
            lines.append(f"- {link.get('text', '')}: {link.get('url', '')}")
    lines.append("")
    lines.append(str(data.get("markdown") or data.get("text") or "").strip())
    if data.get("truncated"):
        lines.append("")
        lines.append("output was truncated")
    return "\n".join(lines).strip()


def _handle_org_extract(args: str) -> str:
    try:
        return _format_extract_response(_extract_via_org_control(args))
    except Exception as error:
        return f"extract failed: {_safe_error(error)}"


def _safe_workflow_steps(raw_steps: Any) -> list[dict[str, str]]:
    if not isinstance(raw_steps, list):
        raise ValueError("workflow steps must be a JSON array")
    if not raw_steps or len(raw_steps) > SAFE_WORKFLOW_STEP_LIMIT:
        raise ValueError("workflow steps must contain 1 to 8 steps")
    steps: list[dict[str, str]] = []
    for index, raw_step in enumerate(raw_steps, start=1):
        if not isinstance(raw_step, dict):
            raise ValueError(f"workflow step {index} must be an object")
        action = _bounded_safe_text(raw_step.get("action", ""), 24, single_line=True)
        selector = _bounded_safe_text(raw_step.get("selector", ""), 512, single_line=True)
        if action not in {"click", "type", "select", "submit"}:
            raise ValueError(f"workflow step {index} has unsupported action")
        if not selector:
            raise ValueError(f"workflow step {index} requires selector")
        step = {"action": action, "selector": selector}
        text = _bounded_safe_text(raw_step.get("text", ""), 2000)
        value = _bounded_safe_text(raw_step.get("value", ""), 512, single_line=True)
        note = _bounded_safe_text(raw_step.get("note", ""), 240, single_line=True)
        if text:
            step["text"] = text
        if value:
            step["value"] = value
        if note:
            step["note"] = note
        steps.append(step)
    return steps


def _safe_workflow_action(action: dict[str, Any]) -> dict[str, Any]:
    raw_steps = (action.get("payload") or {}).get("steps") if isinstance(action.get("payload"), dict) else []
    try:
        safe_steps = _safe_workflow_steps(raw_steps)
    except ValueError:
        safe_steps = []
    decision = action.get("decision") if isinstance(action.get("decision"), dict) else {}
    return {
        "action_id": _bounded_safe_text(action.get("action_id", ""), 64, single_line=True),
        "request_id": _bounded_safe_text(action.get("request_id", ""), 64, single_line=True),
        "status": _bounded_safe_text(action.get("status", ""), 32, single_line=True),
        "target": _bounded_safe_text(action.get("target", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
        "action_type": _bounded_safe_text(action.get("action_type", ""), 80, single_line=True),
        "steps": safe_steps,
        "decision": {
            "allowed": bool(decision.get("allowed", False)),
            "reason": _bounded_safe_text(decision.get("reason", ""), SAFE_ERROR_LIMIT, single_line=True),
            "required_approval_level": _bounded_safe_text(
                decision.get("required_approval_level", ""), 64, single_line=True
            )
            or None,
        },
    }


def _workflow_via_org_control(url: str, steps: list[dict[str, str]]) -> dict[str, Any]:
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("usage: /org workflow <url> <json_steps>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/browser/workflow",
        payload={
            "url": clean_url,
            "steps": steps,
            "department": "browser",
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
            "include_screenshot": False,
        },
    )
    return _safe_workflow_action(data)


def _format_workflow_proposal(data: dict[str, Any]) -> str:
    decision = data.get("decision") if isinstance(data.get("decision"), dict) else {}
    if data.get("status") == "blocked" or not decision.get("allowed", False):
        return f"workflow blocked: {decision.get('reason', 'unknown')}"
    action_id = str(data.get("action_id", ""))
    short_id = action_id[:8]
    steps = data.get("steps") if isinstance(data.get("steps"), list) else []
    lines = [
        f"proposed [{short_id}] browser_workflow {data.get('target', '')}",
        f"steps: {len(steps)}",
        f"status: {data.get('status', 'unknown')}",
        f"use /org approve {action_id}",
        f"then /org execute {action_id}",
    ]
    return "\n".join(lines).strip()


def _handle_org_workflow(args: str) -> str:
    try:
        parts = args.strip().split(None, 1)
        if len(parts) != 2:
            return "usage: /org workflow <url> <json_steps>"
        url, raw_steps = parts
        steps = _safe_workflow_steps(json.loads(raw_steps))
        return _format_workflow_proposal(_workflow_via_org_control(url, steps))
    except json.JSONDecodeError:
        return "workflow failed: steps must be valid JSON"
    except Exception as error:
        return f"workflow failed: {_safe_error(error)}"


SAFE_ACCOUNT_STEP_LIMIT = 16
_ENV_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")


def _safe_account_steps(raw_steps: Any) -> list[dict[str, str]]:
    """Sanitize signup steps before proposing.

    Mirrors the org-control account_create contract: ordinary form actions, a ``type`` step
    may reference a credential by env-var NAME (``env_var``, never an inlined secret), and a
    ``human`` step marks a point the agent must not automate. The plugin never carries a raw
    secret; passing a real value as env_var is rejected here and again by policy.
    """

    if not isinstance(raw_steps, list):
        raise ValueError("signup steps must be a JSON array")
    if not raw_steps or len(raw_steps) > SAFE_ACCOUNT_STEP_LIMIT:
        raise ValueError(f"signup steps must contain 1 to {SAFE_ACCOUNT_STEP_LIMIT} steps")
    steps: list[dict[str, str]] = []
    for index, raw_step in enumerate(raw_steps, start=1):
        if not isinstance(raw_step, dict):
            raise ValueError(f"signup step {index} must be an object")
        action = _bounded_safe_text(raw_step.get("action", ""), 24, single_line=True)
        if action == "human":
            reason = _bounded_safe_text(raw_step.get("reason", raw_step.get("note", "")), 240, single_line=True)
            if not reason:
                raise ValueError(f"signup step {index} human handoff needs a reason")
            steps.append({"action": "human", "reason": reason})
            continue
        if action not in {"click", "type", "select", "submit"}:
            raise ValueError(f"signup step {index} has unsupported action")
        selector = _bounded_safe_text(raw_step.get("selector", ""), 512, single_line=True)
        if not selector:
            raise ValueError(f"signup step {index} requires selector")
        step: dict[str, str] = {"action": action, "selector": selector}
        env_var = _bounded_safe_text(raw_step.get("env_var", ""), 64, single_line=True)
        if env_var:
            if not _ENV_NAME_PATTERN.match(env_var):
                raise ValueError(f"signup step {index} env_var must be an environment variable name")
            step["env_var"] = env_var
        else:
            text = _bounded_safe_text(raw_step.get("text", ""), 2000)
            if text:
                step["text"] = text
        value = _bounded_safe_text(raw_step.get("value", ""), 512, single_line=True)
        if value:
            step["value"] = value
        note = _bounded_safe_text(raw_step.get("note", ""), 240, single_line=True)
        if note:
            step["note"] = note
        steps.append(step)
    return steps


def _signup_via_org_control(url: str, steps: list[dict[str, str]]) -> dict[str, Any]:
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("usage: /org signup <url> <json_steps>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/actions/propose",
        payload={
            "proposer": "org_control",
            "department": "accounts",
            "action_type": "account_create",
            "target": clean_url,
            "description": "Create an account on the owner's behalf (human-approved signup).",
            "risk": "medium",
            "payload": {"steps": steps},
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
        },
    )
    return _safe_workflow_action(data)


def _format_signup_proposal(data: dict[str, Any]) -> str:
    decision = data.get("decision") if isinstance(data.get("decision"), dict) else {}
    if data.get("status") == "blocked" or not decision.get("allowed", False):
        return f"signup blocked: {decision.get('reason', 'unknown')}"
    action_id = str(data.get("action_id", ""))
    lines = [
        f"proposed [{action_id[:8]}] account_create {data.get('target', '')}",
        "this creates an account as you and needs your approval (identity-binding step_up)",
        "I fill what I safely can and hand off CAPTCHA, verification, and payment to you; "
        "I do not solve CAPTCHAs or evade bot checks",
        f"use /org approve {action_id}",
        f"then /org execute {action_id}",
    ]
    return "\n".join(lines).strip()


def _handle_org_signup(args: str) -> str:
    try:
        parts = args.strip().split(None, 1)
        if len(parts) != 2:
            return "usage: /org signup <url> <json_steps>"
        url, raw_steps = parts
        steps = _safe_account_steps(json.loads(raw_steps))
        return _format_signup_proposal(_signup_via_org_control(url, steps))
    except json.JSONDecodeError:
        return "signup failed: steps must be valid JSON"
    except Exception as error:
        return f"signup failed: {_safe_error(error)}"


def _safe_search_response(data: dict[str, Any]) -> dict[str, Any]:
    safe_results = []
    raw_results = data.get("results") if isinstance(data.get("results"), list) else []
    for result in raw_results[:5]:
        if not isinstance(result, dict):
            continue
        safe_results.append(
            {
                "title": _bounded_safe_text(result.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
                "url": _bounded_safe_text(result.get("url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
                "content": _bounded_safe_text(result.get("content", ""), SAFE_SEARCH_SNIPPET_LIMIT),
                "engine": _bounded_safe_text(result.get("engine", ""), 80, single_line=True),
            }
        )
    return {
        "request_id": _bounded_safe_text(data.get("request_id", ""), 64, single_line=True),
        "action_id": _bounded_safe_text(data.get("action_id", ""), 64, single_line=True),
        "query": _bounded_safe_text(data.get("query", ""), SAFE_SEARCH_QUERY_LIMIT, single_line=True),
        "results": safe_results,
        "truncated": bool(data.get("truncated", False)),
        "filtered_count": int(data.get("filtered_count", 0) or 0),
    }


def _search_via_org_control(query: str) -> dict[str, Any]:
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("usage: /org search <query>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/search",
        payload={
            "query": clean_query,
            "limit": 5,
            "department": _env("AGENT_ORG_CONTROL_DEPARTMENT", "phase0") or "phase0",
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
        },
    )
    return _safe_search_response(data)


def _format_search_response(data: dict[str, Any]) -> str:
    lines = [
        f"request_id: {data.get('request_id', '')}",
        f"search: {data.get('query', '')}",
    ]
    results = data.get("results") if isinstance(data.get("results"), list) else []
    if not results:
        lines.append("no results returned")
        return "\n".join(lines).strip()
    lines.append("results:")
    for index, result in enumerate(results, start=1):
        title = str(result.get("title", "")).strip() or "Untitled"
        url = str(result.get("url", "")).strip()
        content = str(result.get("content", "")).strip()
        lines.append(f"{index}. {title}")
        lines.append(f"   {url}")
        if content:
            lines.append(f"   {content}")
    if data.get("truncated"):
        lines.append("more results were filtered or truncated")
    return "\n".join(lines).strip()


def _handle_org_search(args: str) -> str:
    try:
        return _format_search_response(_search_via_org_control(args))
    except Exception as error:
        return f"search failed: {_safe_error(error)}"


def _safe_research_record(raw: dict) -> dict:
    fields = []
    for item in (raw.get("fields") if isinstance(raw.get("fields"), list) else [])[:SAFE_RESEARCH_FIELD_LIMIT]:
        if not isinstance(item, dict):
            continue
        fields.append(
            {
                "field": _bounded_safe_text(item.get("field", ""), 80, single_line=True),
                "value": _bounded_safe_text(item.get("value", ""), SAFE_RESEARCH_VALUE_LIMIT, single_line=True),
                "support": _bounded_safe_text(item.get("support", ""), 16, single_line=True),
                "source_date": _bounded_safe_text(item.get("source_date", ""), 32, single_line=True),
            }
        )
    return {
        "title": _bounded_safe_text(raw.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
        "primary_url": _bounded_safe_text(raw.get("primary_url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
        "verdict": _bounded_safe_text(raw.get("verdict", ""), 32, single_line=True),
        "support_score": float(raw.get("support_score", 0.0) or 0.0),
        "freshness": _bounded_safe_text(raw.get("freshness", "unknown"), 16, single_line=True),
        "fields": fields,
        "verification_notes": [
            _bounded_safe_text(note, SAFE_RESEARCH_NOTE_LIMIT, single_line=True)
            for note in (raw.get("verification_notes") if isinstance(raw.get("verification_notes"), list) else [])[:4]
        ],
    }


def _safe_research_response(data: dict[str, Any]) -> dict[str, Any]:
    def _records(key: str) -> list[dict]:
        raw = data.get(key) if isinstance(data.get(key), list) else []
        return [_safe_research_record(item) for item in raw[:SAFE_RESEARCH_RECORD_LIMIT] if isinstance(item, dict)]

    def _notes(key: str) -> list[str]:
        raw = data.get(key) if isinstance(data.get(key), list) else []
        return [_bounded_safe_text(item, SAFE_RESEARCH_NOTE_LIMIT, single_line=True) for item in raw[:SAFE_RESEARCH_LIST_LIMIT]]

    return {
        "request_id": _bounded_safe_text(data.get("request_id", ""), 64, single_line=True),
        "action_id": _bounded_safe_text(data.get("action_id", ""), 64, single_line=True),
        "objective": _bounded_safe_text(data.get("objective", ""), SAFE_RESEARCH_TOPIC_LIMIT, single_line=True),
        "verified": _records("verified"),
        "could_not_verify": _records("could_not_verify"),
        "coverage_notes": _notes("coverage_notes"),
        "questions_for_user": _notes("questions_for_user"),
        "requirements": _notes("requirements"),
        "rounds_run": int(data.get("rounds_run", 0) or 0),
    }


def _research_submit(topic: str) -> dict[str, str]:
    clean_topic = topic.strip()
    if not clean_topic:
        raise ValueError("usage: /org research <what to research>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/research/jobs",
        payload={
            "topic": clean_topic[:SAFE_RESEARCH_TOPIC_LIMIT],
            "department": "research",
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
        },
        timeout=RESEARCH_HTTP_TIMEOUT_SECONDS,
    )
    return {
        "job_id": _bounded_safe_text(data.get("job_id", ""), 64, single_line=True),
        "action_id": _bounded_safe_text(data.get("action_id", ""), 64, single_line=True),
        "request_id": _bounded_safe_text(data.get("request_id", ""), 64, single_line=True),
    }


def _research_job_status(job_id: str) -> str:
    data = _http_call(
        "GET", f"{_org_control_url()}/v1/jobs/{job_id}", timeout=RESEARCH_HTTP_TIMEOUT_SECONDS
    )
    return _bounded_safe_text(data.get("status", ""), 32, single_line=True)


def _research_report_from_action(action_id: str, request_id: str) -> dict[str, Any]:
    data = _http_call(
        "GET", f"{_org_control_url()}/v1/actions/{action_id}", timeout=RESEARCH_HTTP_TIMEOUT_SECONDS
    )
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    merged = dict(result)
    merged["request_id"] = request_id
    merged["action_id"] = action_id
    return _safe_research_response(merged)


def _research_via_org_control(topic: str) -> dict[str, Any]:
    """Submit a grounded research run as a durable job and poll it to completion.

    Short status polls replace one ~17 minute socket: the run survives an org-control restart,
    and no single request can time out. If the run is still going past the poll budget, surface
    the job id so the owner can keep watching with /org progress instead of blocking forever.
    """

    submitted = _research_submit(topic)
    job_id = submitted["job_id"]
    elapsed = 0.0
    status = "queued"
    consecutive_failures = 0
    while elapsed <= RESEARCH_TIMEOUT_SECONDS:
        try:
            status = _research_job_status(job_id)
            consecutive_failures = 0
        except Exception:
            # A status-poll blip (brief 500, momentary unreachable) must not kill a run whose
            # durable job is still going. Tolerate a few, then stop polling and surface the job id.
            consecutive_failures += 1
            if consecutive_failures >= RESEARCH_POLL_MAX_FAILURES:
                break
            time.sleep(RESEARCH_POLL_INTERVAL_SECONDS)
            elapsed += RESEARCH_POLL_INTERVAL_SECONDS
            continue
        if status in {"done", "failed", "interrupted"}:
            break
        time.sleep(RESEARCH_POLL_INTERVAL_SECONDS)
        elapsed += RESEARCH_POLL_INTERVAL_SECONDS
    if status == "done":
        return _research_report_from_action(submitted["action_id"], submitted["request_id"])
    if status in {"failed", "interrupted"}:
        raise RuntimeError(f"research job {status} (job {job_id[:8]}); try again")
    raise RuntimeError(f"research is still running (job {job_id[:8]}); use /org progress to watch")


def _format_research_response(data: dict[str, Any]) -> str:
    lines = [
        f"request_id: {data.get('request_id', '')}",
        f"grounded research: {data.get('objective', '')}",
    ]
    verified = data.get("verified") if isinstance(data.get("verified"), list) else []
    if verified:
        lines.append("")
        lines.append(f"verified results ({len(verified)}), every fact quoted from a fetched page:")
        for index, record in enumerate(verified, start=1):
            lines.append(f"{index}. {record.get('title', '')}")
            lines.append(f"   link: {record.get('primary_url', '')}")
            lines.append(
                f"   support: {record.get('support_score', 0.0):.0%}, freshness: {record.get('freshness', 'unknown')}"
            )
            for field in record.get("fields", []):
                lines.append(f"   - {field.get('field', '')}: {field.get('value', '')}")
            for note in record.get("verification_notes", []):
                lines.append(f"   note: {note}")
    else:
        lines.append("")
        lines.append("no result could be fully verified from fetched pages this run")
    could_not = data.get("could_not_verify") if isinstance(data.get("could_not_verify"), list) else []
    partial = [
        record
        for record in could_not
        if any(field.get("support") != "unknown" for field in record.get("fields", []))
    ]
    if partial:
        lines.append("")
        lines.append(f"partially verified ({len(partial)}), quoted facts with gaps to confirm:")
        for record in partial[:4]:
            lines.append(f"- {record.get('title', '')}")
            lines.append(f"  link: {record.get('primary_url', '')}")
            for field in record.get("fields", []):
                if field.get("support") != "unknown":
                    lines.append(f"  - {field.get('field', '')}: {field.get('value', '')}")
            gaps = [f.get("field", "") for f in record.get("fields", []) if f.get("support") == "unknown"]
            if gaps:
                lines.append(f"  confirm before viewing: {', '.join(gaps[:8])}")
    leads = [record for record in could_not if record not in partial]
    if leads:
        lines.append("")
        lines.append(f"could not verify ({len(leads)}), leads only, not confirmed:")
        for record in leads[:4]:
            lines.append(f"- {record.get('title', '')}: {record.get('primary_url', '')}")
    notes = data.get("coverage_notes") if isinstance(data.get("coverage_notes"), list) else []
    if notes:
        lines.append("")
        lines.append("coverage:")
        for note in notes:
            lines.append(f"- {note}")
    requirements = data.get("requirements") if isinstance(data.get("requirements"), list) else []
    if requirements:
        lines.append("")
        lines.append("to get further, this needs:")
        for item in requirements:
            lines.append(f"- {item}")
    questions = data.get("questions_for_user") if isinstance(data.get("questions_for_user"), list) else []
    if questions:
        lines.append("")
        lines.append("questions for you:")
        for question in questions:
            lines.append(f"- {question}")
    return "\n".join(lines).strip()


def _handle_org_research(args: str) -> str:
    try:
        return _format_research_response(_research_via_org_control(args))
    except Exception as error:
        return f"research failed: {_safe_error(error)}"


def _safe_progress_event(raw: dict[str, Any]) -> dict[str, Any]:
    detail = raw.get("detail") if isinstance(raw.get("detail"), dict) else {}
    return {
        "stage": _bounded_safe_text(raw.get("stage", ""), 64, single_line=True),
        "elapsed_seconds": float(raw.get("elapsed_seconds", 0.0) or 0.0),
        "detail": {
            _bounded_safe_text(key, 48, single_line=True): _bounded_safe_text(str(value), 120, single_line=True)
            for key, value in list(detail.items())[:8]
        },
    }


def _safe_progress_response(data: dict[str, Any]) -> dict[str, Any]:
    events = data.get("events") if isinstance(data.get("events"), list) else []
    counters = data.get("counters") if isinstance(data.get("counters"), dict) else {}
    return {
        "found": bool(data.get("found", False)),
        "run_id": _bounded_safe_text(data.get("run_id", ""), 64, single_line=True),
        "topic": _bounded_safe_text(data.get("topic", ""), 200, single_line=True),
        "status": _bounded_safe_text(data.get("status", ""), 32, single_line=True),
        "stage": _bounded_safe_text(data.get("stage", ""), 64, single_line=True),
        "detail": _safe_progress_event({"detail": data.get("detail")})["detail"],
        "elapsed_seconds": float(data.get("elapsed_seconds", 0.0) or 0.0),
        "counters": {
            _bounded_safe_text(key, 48, single_line=True): value
            for key, value in list(counters.items())[:12]
            if isinstance(value, (int, float))
        },
        "events": [_safe_progress_event(event) for event in events[-5:] if isinstance(event, dict)],
    }


def _progress_via_org_control() -> dict[str, Any]:
    data = _http_call("GET", f"{_org_control_url()}/v1/research/progress")
    return _safe_progress_response(data)


def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    return f"{total // 60}m {total % 60}s"


def _format_progress_response(data: dict[str, Any]) -> str:
    if not data.get("found"):
        return "no research run has been recorded yet"

    def _detail_text(detail: dict[str, Any]) -> str:
        return ", ".join(f"{key}={value}" for key, value in detail.items())

    lines = [f"research progress: {data.get('topic', '')}"]
    stage_detail = _detail_text(data.get("detail", {}))
    stage_line = f"status: {data.get('status', '')}, stage: {data.get('stage', '')}"
    if stage_detail:
        stage_line += f" ({stage_detail})"
    lines.append(stage_line)
    lines.append(f"elapsed: {_format_elapsed(data.get('elapsed_seconds', 0.0))}")
    counters = data.get("counters", {})
    if counters:
        parts = []
        for key in ("pages_fetched", "pages_extracted", "model_calls"):
            if key in counters:
                parts.append(f"{key.replace('_', ' ')}: {int(counters[key])}")
        if "model_seconds" in counters:
            parts.append(f"model time: {_format_elapsed(counters['model_seconds'])}")
        if parts:
            lines.append(", ".join(parts))
    events = data.get("events", [])
    if events:
        lines.append("recent steps:")
        for event in events:
            detail = _detail_text(event.get("detail", {}))
            suffix = f" ({detail})" if detail else ""
            lines.append(
                f"- {_format_elapsed(event.get('elapsed_seconds', 0.0))} {event.get('stage', '')}{suffix}"
            )
    return "\n".join(lines).strip()


def _handle_org_progress() -> str:
    try:
        return _format_progress_response(_progress_via_org_control())
    except Exception as error:
        return f"progress command failed: {_safe_error(error)}"


def _extract_public_urls(text: str) -> list[str]:
    urls = re.findall(r"https?://[^\s<>'\"]+", text)
    clean_urls = []
    for url in urls:
        clean_url = url.rstrip(".,);]")
        if clean_url not in clean_urls:
            clean_urls.append(clean_url)
        if len(clean_urls) >= 3:
            break
    return clean_urls


def _safe_daily_response(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "request_id": _bounded_safe_text(data.get("request_id", ""), 64, single_line=True),
        "action_id": _bounded_safe_text(data.get("action_id", ""), 64, single_line=True),
        "task": _bounded_safe_text(data.get("task", ""), 300, single_line=True),
        "summary": _bounded_safe_text(data.get("summary", ""), SAFE_DAILY_TEXT_LIMIT),
        "draft_reply": _bounded_safe_text(data.get("draft_reply", ""), SAFE_DAILY_TEXT_LIMIT),
        "key_points": [
            _bounded_safe_text(item, 280)
            for item in (data.get("key_points") if isinstance(data.get("key_points"), list) else [])[:SAFE_DAILY_LIST_LIMIT]
        ],
        "open_questions": [
            _bounded_safe_text(item, 280)
            for item in (data.get("open_questions") if isinstance(data.get("open_questions"), list) else [])[:SAFE_DAILY_LIST_LIMIT]
        ],
        "next_actions": [
            _bounded_safe_text(item, 280)
            for item in (data.get("next_actions") if isinstance(data.get("next_actions"), list) else [])[:SAFE_DAILY_LIST_LIMIT]
        ],
        "sources": [
            _bounded_safe_text(item, SAFE_BROWSE_URL_LIMIT, single_line=True)
            for item in (data.get("sources") if isinstance(data.get("sources"), list) else [])[:3]
        ],
        "model_used": _bounded_safe_text(data.get("model_used", ""), 120, single_line=True),
        "truncated": bool(data.get("truncated", False)),
    }


def _daily_assist_via_org_control(task: str, content: str = "", urls: list[str] | None = None, tone: str = "clear") -> dict[str, Any]:
    clean_task = task.strip()
    clean_content = content.strip()
    if not clean_task:
        raise ValueError("usage: /org assist <task and optional pasted content>")
    data = _http_call(
        "POST",
        f"{_org_control_url()}/v1/daily/assist",
        payload={
            "task": clean_task,
            "content": clean_content or None,
            "urls": urls or [],
            "tone": tone or "clear",
            "department": "daily_life",
            "source": _env("AGENT_ORG_CONTROL_SOURCE", "hermes_telegram") or "hermes_telegram",
        },
    )
    return _safe_daily_response(data)


def _format_daily_response(data: dict[str, Any]) -> str:
    lines = [
        f"request_id: {data.get('request_id', '')}",
        f"daily assistant: {data.get('task', '')}",
        "",
        "summary:",
        str(data.get("summary", "")).strip(),
    ]
    draft = str(data.get("draft_reply", "")).strip()
    if draft:
        lines.extend(["", "draft reply:", draft])
    next_actions = data.get("next_actions") if isinstance(data.get("next_actions"), list) else []
    if next_actions:
        lines.append("")
        lines.append("next actions:")
        for item in next_actions:
            lines.append(f"- {item}")
    sources = data.get("sources") if isinstance(data.get("sources"), list) else []
    if sources:
        lines.append("")
        lines.append("sources:")
        for source in sources:
            lines.append(f"- {source}")
    if data.get("truncated"):
        lines.extend(["", "output was truncated"])
    return "\n".join(lines).strip()


def _handle_org_assist(args: str) -> str:
    try:
        clean = args.strip()
        if "\n\n" in clean:
            task, content = clean.split("\n\n", 1)
        elif len(clean) > 500:
            task, content = "Daily assistant request from Telegram", clean
        else:
            task, content = clean, ""
        return _format_daily_response(_daily_assist_via_org_control(task, content, _extract_public_urls(clean), "clear"))
    except Exception as error:
        return f"assist failed: {_safe_error(error)}"


def _safe_maintenance_report(data: dict[str, Any]) -> dict[str, Any]:
    report = data.get("report") if isinstance(data.get("report"), dict) else data
    if not isinstance(report, dict):
        report = {}
    return {
        "report_id": _bounded_safe_text(report.get("report_id", ""), 80, single_line=True),
        "request_id": _bounded_safe_text(report.get("request_id", ""), 80, single_line=True),
        "action_id": _bounded_safe_text(report.get("action_id", ""), 80, single_line=True),
        "status": _bounded_safe_text(report.get("status", "unknown"), 32, single_line=True),
        "summary": _bounded_safe_text(report.get("summary", ""), SAFE_MAINTENANCE_TEXT_LIMIT),
        "checks": [
            {
                "name": _bounded_safe_text(item.get("name", ""), 140, single_line=True),
                "status": _bounded_safe_text(item.get("status", "unknown"), 40, single_line=True),
                "summary": _bounded_safe_text(item.get("summary", ""), 240, single_line=True),
            }
            for item in (report.get("checks") if isinstance(report.get("checks"), list) else [])[:SAFE_MAINTENANCE_LIST_LIMIT]
            if isinstance(item, dict)
        ],
        "findings": [
            {
                "severity": _bounded_safe_text(item.get("severity", "low"), 40, single_line=True),
                "title": _bounded_safe_text(item.get("title", ""), 140, single_line=True),
                "summary": _bounded_safe_text(item.get("summary", ""), 240, single_line=True),
            }
            for item in (report.get("findings") if isinstance(report.get("findings"), list) else [])[:SAFE_MAINTENANCE_LIST_LIMIT]
            if isinstance(item, dict)
        ],
        "recommended_next_actions": [
            _bounded_safe_text(item, 280)
            for item in (report.get("recommended_next_actions") if isinstance(report.get("recommended_next_actions"), list) else [])[
                :SAFE_MAINTENANCE_LIST_LIMIT
            ]
        ],
        "skill_proposals": [
            _bounded_safe_text(item, 280)
            for item in (report.get("skill_proposals") if isinstance(report.get("skill_proposals"), list) else [])[:SAFE_MAINTENANCE_LIST_LIMIT]
        ],
    }


def _maintenance_via_org_control(run_review: bool = False) -> dict[str, Any]:
    if run_review:
        data = _http_call("POST", f"{_org_control_url()}/v1/maintenance/review", payload={})
    else:
        data = _http_call("GET", f"{_org_control_url()}/v1/maintenance/reports/latest")
    return _safe_maintenance_report(data)


def _format_maintenance_response(data: dict[str, Any]) -> str:
    if not data.get("report_id"):
        return "no maintenance report yet; use /org maintenance review to run a lightweight local review"
    lines = [
        f"maintenance: {data.get('status', 'unknown')}",
        f"request_id: {data.get('request_id', '')}",
        "",
        str(data.get("summary", "")).strip(),
    ]
    checks = data.get("checks") if isinstance(data.get("checks"), list) else []
    if checks:
        lines.append("")
        lines.append("checks:")
        for check in checks:
            lines.append(f"- {check.get('status', 'unknown')}: {check.get('name', '')}, {check.get('summary', '')}")
    findings = data.get("findings") if isinstance(data.get("findings"), list) else []
    if findings:
        lines.append("")
        lines.append("findings:")
        for finding in findings:
            lines.append(f"- {finding.get('severity', 'low')}: {finding.get('title', '')}")
    next_actions = data.get("recommended_next_actions") if isinstance(data.get("recommended_next_actions"), list) else []
    if next_actions:
        lines.append("")
        lines.append("next actions:")
        for item in next_actions:
            lines.append(f"- {item}")
    return "\n".join(lines).strip()


def _handle_org_maintenance(args: str) -> str:
    try:
        return _format_maintenance_response(_maintenance_via_org_control(run_review=args.strip().lower() == "review"))
    except Exception as error:
        return f"maintenance failed: {_safe_error(error)}"


def _handle_org_remember(args: str) -> str:
    content = args.strip()
    if not content:
        return "usage: /org remember <fact or preference>"
    try:
        result = _http_call(
            "POST",
            f"{_org_control_url()}/v1/memory/remember",
            payload={
                "target": "user" if re.search(r"(?i)\b(?:i|my|me)\b", content) else "memory",
                "content": content,
                "source": "hermes_telegram",
            },
        )
        if not result.get("stored", False):
            return f"memory not stored: {result.get('reason', 'unknown')}"
        return f"remembered: {content}"
    except Exception as error:
        return f"remember failed: {_safe_error(error)}"


def _handle_org_memories() -> str:
    try:
        data = _http_call("GET", f"{_org_control_url()}/v1/memory")
        entries = data.get("entries") or []
        if not entries:
            return "no shared memories yet"
        lines = [f"shared memories ({len(entries)}):"]
        for entry in entries:
            target = str(entry.get("target", "memory"))
            content = str(entry.get("content", "")).strip()
            if len(content) > 160:
                content = f"{content[:157]}..."
            lines.append(f"- [{target}] {content}")
        return "\n".join(lines)
    except Exception as error:
        return f"memories command failed: {_safe_error(error)}"


def _handle_org_command(raw_args: str) -> str:
    try:
        stripped = raw_args.strip()
        if stripped.lower().startswith("propose "):
            return _handle_org_propose(stripped[len("propose "):].strip())
        if stripped.lower() == "browse" or stripped.lower().startswith("browse "):
            return _handle_org_browse(stripped[len("browse"):].strip())
        if stripped.lower() == "extract" or stripped.lower().startswith("extract "):
            return _handle_org_extract(stripped[len("extract"):].strip())
        if stripped.lower() == "workflow" or stripped.lower().startswith("workflow "):
            return _handle_org_workflow(stripped[len("workflow"):].strip())
        if stripped.lower() == "signup" or stripped.lower().startswith("signup "):
            return _handle_org_signup(stripped[len("signup"):].strip())
        if stripped.lower() == "search" or stripped.lower().startswith("search "):
            return _handle_org_search(stripped[len("search"):].strip())
        if stripped.lower() == "research" or stripped.lower().startswith("research "):
            return _handle_org_research(stripped[len("research"):].strip())
        if stripped.lower() == "progress":
            return _handle_org_progress()
        if stripped.lower() == "assist" or stripped.lower().startswith("assist "):
            return _handle_org_assist(stripped[len("assist"):].strip())
        if stripped.lower() == "maintenance" or stripped.lower().startswith("maintenance "):
            return _handle_org_maintenance(stripped[len("maintenance"):].strip())
        if stripped.lower().startswith("remember "):
            return _handle_org_remember(stripped[len("remember "):].strip())
        if stripped.lower() == "memories":
            return _handle_org_memories()
        if stripped.lower() == "actions":
            return _handle_actions_command("")
        if stripped.lower() == "tasks" or stripped.lower() == "queue":
            return _handle_tasks_command("")
        if stripped.lower().startswith("approve "):
            return _handle_approve_command(stripped[len("approve "):].strip())
        if stripped.lower().startswith("execute "):
            return _handle_execute_command(stripped[len("execute "):].strip())
        if stripped.lower().startswith("resume "):
            return _handle_resume_command(stripped[len("resume "):].strip())
        if stripped.lower().startswith("deny "):
            return _handle_deny_command(stripped[len("deny "):].strip())
        return _format_response(_post_org_request(raw_args))
    except Exception as error:
        return f"org-control request failed: {_safe_error(error)}"


def _handle_actions_command(raw_args: str) -> str:
    del raw_args
    try:
        data = _http_call("GET", f"{_org_control_url()}/v1/actions")
        proposed = [a for a in (data.get("actions") or []) if a.get("status") == "proposed"]
        if not proposed:
            return "no pending proposed actions"
        lines = [f"pending actions ({len(proposed)}):"]
        for action in proposed:
            lines.append(_format_action_line(action))
        return "\n".join(lines)
    except Exception as error:
        return f"actions command failed: {_safe_error(error)}"


def _handle_tasks_command(raw_args: str) -> str:
    """The owner's queue: everything waiting on a human, with the command to clear each."""

    del raw_args
    try:
        data = _http_call("GET", f"{_org_control_url()}/v1/tasks/pending")
        items = data.get("items") if isinstance(data.get("items"), list) else []
        if not items:
            return "your task queue is empty; nothing is waiting on you"
        lines = [f"your task queue ({len(items)}):"]
        for item in items[:SAFE_RESEARCH_LIST_LIMIT]:
            if not isinstance(item, dict):
                continue
            action_id = _bounded_safe_text(item.get("action_id", ""), 64, single_line=True)
            action_type = _bounded_safe_text(item.get("action_type", ""), 48, single_line=True)
            needs = _bounded_safe_text(item.get("needs", "review"), 16, single_line=True)
            target = _bounded_safe_text(item.get("target", ""), SAFE_BROWSE_URL_LIMIT, single_line=True)
            awaiting = _bounded_safe_text(item.get("awaiting", ""), SAFE_ERROR_LIMIT, single_line=True)
            command = "resume" if needs == "resume" else "approve"
            lines.append(f"- [{action_id[:8]}] {action_type} {target}".rstrip())
            if awaiting:
                lines.append(f"  waiting on: {awaiting}")
            lines.append(f"  do: /org {command} {action_id}")
        return "\n".join(lines).strip()
    except Exception as error:
        return f"tasks command failed: {_safe_error(error)}"


def _first_arg(raw_args: str) -> str:
    return raw_args.strip().split(None, 1)[0] if raw_args and raw_args.strip() else ""


def _validate_action_id(raw_id: str) -> str | None:
    try:
        return str(UUID(_first_arg(raw_id)))
    except (ValueError, AttributeError):
        return None


def _resolve_action_id(raw_args: str) -> tuple[str | None, str | None]:
    candidate = _first_arg(raw_args)
    if not candidate:
        return None, "missing"

    full_id = _validate_action_id(candidate)
    if full_id:
        return full_id, None

    if not re.fullmatch(r"[0-9a-fA-F]{8,}", candidate):
        return None, "invalid"

    data = _http_call("GET", f"{_org_control_url()}/v1/actions")
    matches = [
        str(action.get("action_id", ""))
        for action in (data.get("actions") or [])
        if str(action.get("action_id", "")).lower().startswith(candidate.lower())
    ]
    matches = [match for match in matches if _validate_action_id(match)]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "ambiguous"
    return None, "not_found"


def _handle_approve_command(raw_args: str) -> str:
    try:
        action_id, resolve_error = _resolve_action_id(raw_args)
        if not action_id:
            if resolve_error == "missing":
                return "usage: /org approve <action_id>"
            if resolve_error == "ambiguous":
                return "action ID prefix matched more than one action; use the full UUID from /org actions"
            if resolve_error == "not_found":
                return "action ID prefix was not found; run /org actions and copy the ID again"
            return "usage: /org approve <action_id>"
        human_token = _env("AGENT_ORG_CONTROL_HUMAN_TOKEN")
        if not human_token:
            return "Approval is not configured on this workstation. Run the local token setup script and restart Hermes."
        base = _org_control_url()
        action = _http_call(
            "POST",
            f"{base}/v1/actions/{action_id}/approve",
            payload={"actor": "human", "reason": "approved via telegram"},
            extra_headers={HUMAN_TOKEN_HEADER: human_token},
        )
        if action.get("status") != "approved":
            return f"approve blocked: {(action.get('decision') or {}).get('reason', 'unknown')}"
        action_type = str(action.get("action_type", ""))
        target = str(action.get("target", ""))
        if action_type == "browser_read" and target == "agent-org://local-test-page":
            result = _http_call("POST", f"{base}/v1/actions/{action_id}/execute", payload={"actor": "hermes"})
            output = result.get("output") or {}
            title = str(output.get("title", ""))
            text = str(output.get("text", ""))
            return f"executed: {title}\n{text}"
        short_id = str(action.get("action_id", ""))[:8]
        if action_type == "browser_workflow":
            return (
                f"approved [{short_id}] {action_type} {target}\n"
                f"status: {action.get('status')}\n"
                f"use /org execute {action_id} to run this approved workflow"
            )
        return (
            f"approved [{short_id}] {action_type} {target}\n"
            f"status: {action.get('status')}\n"
            "approval recorded; no executor yet for this action type"
        )
    except Exception as error:
        return f"approve failed: {_safe_error(error)}"


def _safe_execute_output(output: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(output, dict):
        return None
    steps = []
    raw_steps = output.get("steps") if isinstance(output.get("steps"), list) else []
    for raw_step in raw_steps[:SAFE_WORKFLOW_STEP_LIMIT]:
        if not isinstance(raw_step, dict):
            continue
        steps.append(
            {
                "index": int(raw_step.get("index", len(steps) + 1) or len(steps) + 1),
                "action": _bounded_safe_text(raw_step.get("action", ""), 24, single_line=True),
                "selector": _bounded_safe_text(raw_step.get("selector", ""), 512, single_line=True),
                "status": _bounded_safe_text(raw_step.get("status", ""), 80, single_line=True),
                "title": _bounded_safe_text(raw_step.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
                "final_url": _bounded_safe_text(raw_step.get("final_url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
            }
        )
    return {
        "title": _bounded_safe_text(output.get("title", ""), SAFE_BROWSE_TITLE_LIMIT, single_line=True),
        "final_url": _bounded_safe_text(output.get("final_url") or output.get("url", ""), SAFE_BROWSE_URL_LIMIT, single_line=True),
        "text": _bounded_safe_text(output.get("text", ""), SAFE_WORKFLOW_TEXT_LIMIT),
        "error": _bounded_safe_text(output.get("error", ""), SAFE_ERROR_LIMIT, single_line=True),
        "steps": steps,
    }


def _format_paused_signup(action_id: str, action_type: str, raw_output: dict[str, Any]) -> str:
    awaiting = _bounded_safe_text(raw_output.get("awaiting", ""), SAFE_ERROR_LIMIT, single_line=True)
    note = _bounded_safe_text(raw_output.get("note", ""), SAFE_WORKFLOW_TEXT_LIMIT)
    lines = [
        f"paused [{action_id[:8]}] {action_type}",
        "status: awaiting_human",
        f"awaiting: {awaiting}" if awaiting else "awaiting: a step you must complete",
    ]
    if note:
        lines.append(note)
    lines.append(f"solve that one step in the live session, then /org resume {action_id}")
    return "\n".join(lines).strip()


def _format_execute_response(data: dict[str, Any]) -> str:
    action = data.get("action") if isinstance(data.get("action"), dict) else {}
    action_id = str(action.get("action_id", ""))
    action_type = str(action.get("action_type", ""))
    status = str(action.get("status", ""))
    raw_output = data.get("output") if isinstance(data.get("output"), dict) else {}
    if status == "awaiting_human":
        return _format_paused_signup(action_id, action_type, raw_output)
    output = _safe_execute_output(raw_output or None)
    decision = action.get("decision") if isinstance(action.get("decision"), dict) else {}
    if output is None:
        reason = _bounded_safe_text(decision.get("reason", "execution did not return output"), SAFE_ERROR_LIMIT, single_line=True)
        return f"execute blocked [{action_id[:8]}] {action_type}\nstatus: {status or 'unknown'}\nreason: {reason}"
    if output.get("error"):
        return f"execute failed [{action_id[:8]}] {action_type}\n{output['error']}"
    lines = [
        f"executed [{action_id[:8]}] {action_type}",
        f"status: {status}",
    ]
    if output.get("title"):
        lines.append(f"title: {output['title']}")
    if output.get("final_url"):
        lines.append(f"final_url: {output['final_url']}")
    steps = output.get("steps") if isinstance(output.get("steps"), list) else []
    if steps:
        lines.append("steps:")
        for step in steps:
            lines.append(
                f"- {step.get('index')}. {step.get('action')} {step.get('selector')} {step.get('status')}".strip()
            )
    if output.get("text"):
        lines.append("")
        lines.append(str(output["text"]))
    return "\n".join(lines).strip()


def _handle_execute_command(raw_args: str) -> str:
    try:
        action_id, resolve_error = _resolve_action_id(raw_args)
        if not action_id:
            if resolve_error == "missing":
                return "usage: /org execute <action_id>"
            if resolve_error == "ambiguous":
                return "action ID prefix matched more than one action; use the full UUID from /org actions"
            if resolve_error == "not_found":
                return "action ID prefix was not found; run /org actions and copy the ID again"
            return "usage: /org execute <action_id>"
        result = _http_call(
            "POST",
            f"{_org_control_url()}/v1/actions/{action_id}/execute",
            payload={"actor": "hermes"},
        )
        return _format_execute_response(result)
    except Exception as error:
        return f"execute failed: {_safe_error(error)}"


def _handle_resume_command(raw_args: str) -> str:
    try:
        action_id, resolve_error = _resolve_action_id(raw_args)
        if not action_id:
            if resolve_error == "ambiguous":
                return "action ID prefix matched more than one action; use the full UUID from /org actions"
            if resolve_error == "not_found":
                return "action ID prefix was not found; run /org actions and copy the ID again"
            return "usage: /org resume <action_id>"
        human_token = _env("AGENT_ORG_CONTROL_HUMAN_TOKEN")
        if not human_token:
            return "Resume is not configured on this workstation. Run the local token setup script and restart Hermes."
        result = _http_call(
            "POST",
            f"{_org_control_url()}/v1/actions/{action_id}/resume",
            payload={"actor": "human", "reason": "resumed after solving the live step"},
            extra_headers={HUMAN_TOKEN_HEADER: human_token},
        )
        return _format_execute_response(result)
    except Exception as error:
        return f"resume failed: {_safe_error(error)}"


def _handle_deny_command(raw_args: str) -> str:
    try:
        action_id, resolve_error = _resolve_action_id(raw_args)
        if not action_id:
            if resolve_error == "missing":
                return "usage: /org deny <action_id>"
            if resolve_error == "ambiguous":
                return "action ID prefix matched more than one action; use the full UUID from /org actions"
            if resolve_error == "not_found":
                return "action ID prefix was not found; run /org actions and copy the ID again"
            return "usage: /org deny <action_id>"
        token = _env("AGENT_ORG_CONTROL_HUMAN_TOKEN")
        action = _http_call(
            "POST",
            f"{_org_control_url()}/v1/actions/{action_id}/reject",
            payload={"actor": "human" if token else "gateway", "reason": "denied via telegram"},
            extra_headers={HUMAN_TOKEN_HEADER: token} if token else None,
        )
        if action.get("status") != "rejected":
            return "deny blocked: action is no longer eligible"
        short_id = str(action.get("action_id", action_id))[:8]
        return f"denied [{short_id}] status: {action.get('status')}"
    except Exception as error:
        return f"deny failed: {_safe_error(error)}"


def _handle_agentorg_request(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        message = str(params.get("message", ""))
        department = params.get("department")
        source = params.get("source")
        data = _post_org_request(
            message=message,
            department=str(department) if department else None,
            source=str(source) if source else None,
        )
        return json.dumps({"success": True, "response": data}, ensure_ascii=True)
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_browse(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        return json.dumps(
            {"success": True, "response": _browse_via_org_control(str(params.get("url", "")))},
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_search(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        return json.dumps(
            {"success": True, "response": _search_via_org_control(str(params.get("query", "")))},
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_research(params: dict[str, Any], **kwargs):
    """Return the finished, user-ready report text rather than raw JSON.

    Live finding 2026-06-12: given the structured JSON, the small chat model summarized
    the report into generic advice and dropped every real lead, link, and requirement.
    Handing it final prose with an explicit relay instruction makes the deterministic
    report the message, not source material for the model to rewrite.
    """

    del kwargs
    try:
        report_text = _format_research_response(_research_via_org_control(str(params.get("topic", ""))))
        return (
            "FINAL RESEARCH REPORT. Relay everything below to the user verbatim and complete, "
            "including every link, every Unknown, and the requirements section. Do not summarize, "
            "shorten, reorder, or add listings, sources, or advice of your own.\n\n" + report_text
        )
    except Exception as error:
        return f"research failed: {_safe_error(error)}"


def _handle_agentorg_extract(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        return json.dumps(
            {"success": True, "response": _extract_via_org_control(str(params.get("url", "")))},
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_workflow(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        steps = _safe_workflow_steps(params.get("steps"))
        return json.dumps(
            {"success": True, "response": _workflow_via_org_control(str(params.get("url", "")), steps)},
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_assist(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        raw_urls = params.get("urls")
        urls = [str(item) for item in raw_urls if str(item).strip()][:3] if isinstance(raw_urls, list) else []
        return json.dumps(
            {
                "success": True,
                "response": _daily_assist_via_org_control(
                    task=str(params.get("task", "")),
                    content=str(params.get("content", "") or ""),
                    urls=urls,
                    tone=str(params.get("tone", "clear") or "clear"),
                ),
            },
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _handle_agentorg_maintenance(params: dict[str, Any], **kwargs):
    del kwargs
    try:
        return json.dumps(
            {
                "success": True,
                "response": _maintenance_via_org_control(run_review=bool(params.get("run_review", False))),
            },
            ensure_ascii=True,
        )
    except Exception as error:
        return json.dumps({"success": False, "error": _safe_error(error)}, ensure_ascii=True)


def _is_telegram_context(values: dict[str, Any]) -> bool:
    for key in ("platform", "surface", "session_key", "toolset", "toolsets"):
        value = values.get(key)
        if value is not None and "telegram" in str(value).lower():
            return True
    return False


def _block_non_org_tools_in_telegram(tool_name: str, args: dict[str, Any], task_id: str | None = None, **kwargs):
    del args, task_id
    if not _is_telegram_context(kwargs):
        return None
    if tool_name in {
        "agentorg_request",
        "agentorg_browse",
        "agentorg_search",
        "agentorg_research",
        "agentorg_extract",
        "agentorg_workflow",
        "agentorg_assist",
        "agentorg_maintenance",
    }:
        return None
    return {
        "action": "block",
        "message": "Telegram sessions can only use org-control tools through agent-org-control.",
    }


def register(ctx):
    schema = {
        "name": "agentorg_request",
        "description": "Send a controlled request to the local org-control API.",
        "parameters": {
            "type": "object",
            "properties": {
                "message": {
                    "type": "string",
                    "description": "The user request to route through org-control.",
                },
                "department": {
                    "type": "string",
                    "description": "Optional department label. Defaults to phase0.",
                },
                "source": {
                    "type": "string",
                    "description": "Optional request source label.",
                },
            },
            "required": ["message"],
        },
    }
    ctx.register_tool(
        name="agentorg_request",
        toolset="agent-org-control",
        schema=schema,
        handler=_handle_agentorg_request,
        description="Send a controlled request through org-control.",
    )
    browse_schema = {
        "name": "agentorg_browse",
        "description": "Propose a controlled browser read through the local org-control API.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to read through org-control.",
                },
            },
            "required": ["url"],
        },
    }
    ctx.register_tool(
        name="agentorg_browse",
        toolset="agent-org-control",
        schema=browse_schema,
        handler=_handle_agentorg_browse,
        description="Propose a controlled browser read through org-control.",
    )
    search_schema = {
        "name": "agentorg_search",
        "description": "Search the public web through the local org-control API.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The public web search query.",
                },
            },
            "required": ["query"],
        },
    }
    ctx.register_tool(
        name="agentorg_search",
        toolset="agent-org-control",
        schema=search_schema,
        handler=_handle_agentorg_search,
        description="Run a controlled public web search through org-control.",
    )
    research_schema = {
        "name": "agentorg_research",
        "description": (
            "Run grounded deep research through org-control: searches the public web, fetches and "
            "verifies sources, and returns only results whose facts are quoted from fetched pages. "
            "Use this for any request to find, compare, or verify real-world items such as rentals, "
            "products, services, or facts. Slow but verified; unverifiable fields come back Unknown. "
            "You DO have live web access through this tool; never tell the user you cannot browse "
            "or search the web. The tool returns a finished report already formatted for the user: "
            "relay it verbatim and complete, including every link and the requirements section. "
            "Do not summarize it or add listings, sources, or advice of your own. While a run is "
            "in flight the user can send /org progress to see the live stage, pages fetched, and "
            "model-call counts; mention that when a run will take a while."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "What to research, including constraints and preferences.",
                },
            },
            "required": ["topic"],
        },
    }
    ctx.register_tool(
        name="agentorg_research",
        toolset="agent-org-control",
        schema=research_schema,
        handler=_handle_agentorg_research,
        description="Run grounded, source-verified deep research through org-control.",
    )
    extract_schema = {
        "name": "agentorg_extract",
        "description": "Extract clean markdown from a public web page through the local org-control API.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to extract through org-control.",
                },
            },
            "required": ["url"],
        },
    }
    ctx.register_tool(
        name="agentorg_extract",
        toolset="agent-org-control",
        schema=extract_schema,
        handler=_handle_agentorg_extract,
        description="Extract public web page markdown through org-control.",
    )
    workflow_schema = {
        "name": "agentorg_workflow",
        "description": "Propose a supervised browser workflow through the local org-control API.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The public URL where the workflow starts.",
                },
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": ["click", "type", "select", "submit"]},
                            "selector": {"type": "string"},
                            "text": {"type": "string"},
                            "value": {"type": "string"},
                            "note": {"type": "string"},
                        },
                        "required": ["action", "selector"],
                    },
                    "description": "One to eight bounded workflow steps.",
                },
            },
            "required": ["url", "steps"],
        },
    }
    ctx.register_tool(
        name="agentorg_workflow",
        toolset="agent-org-control",
        schema=workflow_schema,
        handler=_handle_agentorg_workflow,
        description="Propose a supervised browser workflow through org-control.",
    )
    assist_schema = {
        "name": "agentorg_assist",
        "description": "Summarize pasted text or public URLs and draft a reply through org-control.",
        "parameters": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "What the daily assistant should do.",
                },
                "content": {
                    "type": "string",
                    "description": "Optional pasted text to process transiently.",
                },
                "urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional public URLs, up to 3.",
                },
                "tone": {
                    "type": "string",
                    "description": "Optional draft tone.",
                },
            },
            "required": ["task"],
        },
    }
    ctx.register_tool(
        name="agentorg_assist",
        toolset="agent-org-control",
        schema=assist_schema,
        handler=_handle_agentorg_assist,
        description="Run draft-only daily assistant work through org-control.",
    )
    maintenance_schema = {
        "name": "agentorg_maintenance",
        "description": "Read the latest maintenance report or run a lightweight ledger review through org-control.",
        "parameters": {
            "type": "object",
            "properties": {
                "run_review": {
                    "type": "boolean",
                    "description": "When true, run the lightweight org-control maintenance review.",
                },
            },
            "required": [],
        },
    }
    ctx.register_tool(
        name="agentorg_maintenance",
        toolset="agent-org-control",
        schema=maintenance_schema,
        handler=_handle_agentorg_maintenance,
        description="Show maintenance status through org-control.",
    )
    ctx.register_command(
        "org",
        handler=_handle_org_command,
        description=(
            "Send a request through org-control. Subcommands: browse <url>, extract <url>, workflow <url> <json_steps>, search <query>, "
            "research <topic> (grounded, source-verified deep research), assist <task>, "
            "maintenance, propose <type> <target> <desc>, remember <fact>, memories, actions, approve <id>, execute <id>, deny <id>."
        ),
    )
    ctx.register_command(
        "actions",
        handler=_handle_actions_command,
        description="List pending proposed actions waiting for approval.",
    )
    ctx.register_command(
        "approve",
        handler=_handle_approve_command,
        description="Approve a proposed action by ID. Workflow actions still require /org execute.",
    )
    ctx.register_command(
        "execute",
        handler=_handle_execute_command,
        description="Execute an approved action by ID.",
    )
    ctx.register_command(
        "deny",
        handler=_handle_deny_command,
        description="Deny a proposed action by ID.",
    )
    ctx.register_hook("pre_tool_call", _block_non_org_tools_in_telegram)
