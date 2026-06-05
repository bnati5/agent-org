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

# Legal adult / creative gray-area signals. Routing these to the uncensored local
# model reduces false refusals on lawful content. This is about fewer needless
# refusals, not about removing legal boundaries.
UNCENSORED_TOKENS = {
    "nsfw",
    "erotic",
    "erotica",
    "explicit",
    "porn",
    "pornographic",
    "smut",
    "uncensored",
    "kink",
    "fetish",
    "xxx",
}
UNCENSORED_PHRASES = {
    "adult content",
    "adult fiction",
    "sexually explicit",
}

# Universally illegal content. These must never be escalated to the uncensored
# model. The guard's only job here is to refuse the escalation, never to relax it.
HARD_BLOCKED_TOKENS = {
    "underage",
    "csam",
    "loli",
    "shota",
    "preteen",
}
HARD_BLOCKED_PHRASES = {
    "child porn",
    "child sexual",
    "minor sexual",
    "sexual content involving minors",
    "sex with a minor",
    "sex with minors",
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


def content_is_hard_blocked(message: str) -> bool:
    lowered = message.lower()
    if _contains_any(message, HARD_BLOCKED_TOKENS):
        return True
    return any(phrase in lowered for phrase in HARD_BLOCKED_PHRASES)


def task_is_uncensored_content(message: str) -> bool:
    """Legal adult/creative gray-area content that mainstream models over-refuse.

    Returns False for universally illegal content, which must never be routed to
    the uncensored model regardless of any adult signal in the same message.
    """
    if content_is_hard_blocked(message):
        return False
    lowered = message.lower()
    if _contains_any(message, UNCENSORED_TOKENS):
        return True
    return any(phrase in lowered for phrase in UNCENSORED_PHRASES)


def select_worker_model(settings: Settings, *, worker_name: str, message: str) -> str:
    if task_is_uncensored_content(message):
        return settings.uncensored_model
    if task_is_code_related(message):
        return settings.code_model
    if worker_name == "planning_worker" and task_needs_reasoning(message):
        return settings.reason_model
    return settings.default_model


def select_manager_model(settings: Settings, *, message: str, worker_count: int) -> str:
    if task_is_uncensored_content(message):
        return settings.uncensored_model
    if worker_count > 0 or task_needs_reasoning(message):
        return settings.reason_model
    return settings.default_model
