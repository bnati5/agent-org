from __future__ import annotations

import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return int(value)


@dataclass(frozen=True)
class Settings:
    local_llm: str = "qwen3:8b"
    ollama_base_url: str = "http://host.docker.internal:11434/"
    searxng_url: str = "http://searxng:8080"
    max_web_research_loops: int = 2
    report_max_chars: int = 6_000
    source_max: int = 12
    source_title_max_chars: int = 240
    source_url_max_chars: int = 1_000

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            local_llm=os.getenv("LOCAL_LLM", "qwen3:8b"),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434/"),
            searxng_url=os.getenv("SEARXNG_URL", "http://searxng:8080"),
            max_web_research_loops=max(1, min(_int_env("MAX_WEB_RESEARCH_LOOPS", 2), 4)),
            report_max_chars=max(500, min(_int_env("DEEP_RESEARCH_REPORT_MAX_CHARS", 6_000), 20_000)),
            source_max=max(1, min(_int_env("DEEP_RESEARCH_SOURCE_MAX", 12), 25)),
            source_title_max_chars=max(40, min(_int_env("DEEP_RESEARCH_SOURCE_TITLE_MAX_CHARS", 240), 500)),
            source_url_max_chars=max(120, min(_int_env("DEEP_RESEARCH_SOURCE_URL_MAX_CHARS", 1_000), 2_000)),
        )
