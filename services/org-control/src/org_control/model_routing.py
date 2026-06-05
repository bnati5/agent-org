from __future__ import annotations

import re

from org_control.config import Settings


CODE_KEYWORDS = {
    "api",
    "bug",
    "code",
    "commit",
    "dockerfile",
    "frontend",
    "function",
    "github",
    "implementation",
    "javascript",
    "patch",
    "pr",
    "python",
    "react",
    "repo",
    "script",
    "typescript",
}

REASON_KEYWORDS = {
    "architecture",
    "compare",
    "decision",
    "hard",
    "legal",
    "plan",
    "risk",
    "strategy",
    "tradeoff",
    "verify",
}


def _tokens(message: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_.+#-]+", message.lower()))


def _contains_any(message: str, keywords: set[str]) -> bool:
    message_tokens = _tokens(message)
    return any(keyword in message_tokens for keyword in keywords)


def task_is_code_related(message: str) -> bool:
    return _contains_any(message, CODE_KEYWORDS)


def task_needs_reasoning(message: str) -> bool:
    return _contains_any(message, REASON_KEYWORDS)


def select_worker_model(settings: Settings, *, worker_name: str, message: str) -> str:
    if task_is_code_related(message):
        return settings.code_model
    if worker_name == "planning_worker" and task_needs_reasoning(message):
        return settings.reason_model
    return settings.default_model


def select_manager_model(settings: Settings, *, message: str, worker_count: int) -> str:
    if worker_count > 0 or task_needs_reasoning(message):
        return settings.reason_model
    return settings.default_model
