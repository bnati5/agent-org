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


RESEARCH_INTENT_TOKENS = {
    "find",
    "finding",
    "search",
    "searching",
    "research",
    "compare",
    "comparing",
    "locate",
    "lookup",
    "scout",
    "hunt",
}

RESEARCH_ENTITY_TOKENS = {
    "listing",
    "listings",
    "rental",
    "rentals",
    "apartment",
    "apartments",
    "condo",
    "condos",
    "house",
    "housing",
    "rent",
    "lease",
    "buy",
    "purchase",
    "price",
    "prices",
    "pricing",
    "product",
    "products",
    "deal",
    "deals",
    "vendor",
    "vendors",
    "flight",
    "flights",
    "hotel",
    "hotels",
    "restaurant",
    "restaurants",
    "laptop",
    "laptops",
    "car",
    "cars",
}

RESEARCH_PHRASES = {
    "real listings",
    "exact links",
    "deep research",
    "deep-research",
    "do not invent",
    "verified listings",
    "verified options",
    "only return real",
}


def request_is_research_shaped(message: str) -> bool:
    """Deterministic detector for requests that need grounded, source-verified research.

    True when the message both expresses search intent and names a real-world purchasable or
    rentable entity, or when it explicitly asks for verified/real results. These requests must
    never be answered by a bare LLM completion: that is the confabulation path that fabricated
    rental listings on 2026-06-09. Routing is deterministic so a small chat model's tool choice
    can never bypass it.
    """

    lowered = message.lower()
    if any(phrase in lowered for phrase in RESEARCH_PHRASES):
        return True
    message_tokens = _tokens(message)
    has_intent = any(token in message_tokens for token in RESEARCH_INTENT_TOKENS)
    has_entity = any(token in message_tokens for token in RESEARCH_ENTITY_TOKENS)
    return has_intent and has_entity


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
