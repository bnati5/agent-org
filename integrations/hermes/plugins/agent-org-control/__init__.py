from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any


DEFAULT_ORG_CONTROL_URL = "http://127.0.0.1:8000"
TOKEN_HEADER = "X-Agent-Org-Token"
SAFE_ERROR_LIMIT = 240
SECRET_PATTERNS = [
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[^'\"\s]+"),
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


def _org_control_url() -> str:
    return _env("AGENT_ORG_CONTROL_URL", DEFAULT_ORG_CONTROL_URL).rstrip("/")


def _timeout_seconds() -> float:
    raw_value = _env("AGENT_ORG_CONTROL_TIMEOUT_SECONDS", "30")
    try:
        return max(1.0, min(float(raw_value), 120.0))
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


def _handle_org_command(raw_args: str) -> str:
    try:
        return _format_response(_post_org_request(raw_args))
    except Exception as error:
        return f"org-control request failed: {_safe_error(error)}"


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
    if tool_name == "agentorg_request":
        return None
    return {
        "action": "block",
        "message": "Phase 0C Telegram sessions can only use /org through org-control.",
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
    ctx.register_command(
        "org",
        handler=_handle_org_command,
        description="Send a request through org-control.",
    )
    ctx.register_hook("pre_tool_call", _block_non_org_tools_in_telegram)
