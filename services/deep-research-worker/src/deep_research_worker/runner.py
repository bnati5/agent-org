from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

from deep_research_worker.config import Settings
from deep_research_worker.models import ResearchResponse, ResearchSource


class ResearchExecutionError(RuntimeError):
    pass


class ResearchRunner(Protocol):
    def run(self, topic: str, max_loops: int | None = None) -> ResearchResponse: ...


SECRET_PATTERNS = [
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)\b(?:bearer\s+)?[A-Za-z0-9._\-]{24,}\.[A-Za-z0-9._\-]{24,}\.[A-Za-z0-9._\-]{16,}\b"),
]
URL_PATTERN = re.compile(r"https?://[^\s<>)\]\"']+", re.IGNORECASE)


def redact_text(value: str) -> str:
    text = str(value or "")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def _bounded_text(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", redact_text(str(value or "")))
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _extract_sources(report: str, settings: Settings) -> list[ResearchSource]:
    found: list[ResearchSource] = []
    seen: set[str] = set()
    for line in report.splitlines():
        urls = URL_PATTERN.findall(line)
        if not urls:
            continue
        for url in urls:
            clean_url = url.rstrip(".,;:")
            if clean_url in seen:
                continue
            seen.add(clean_url)
            title = re.sub(r"https?://\S+", "", line).strip(" -*:") or clean_url
            found.append(
                ResearchSource(
                    title=_bounded_text(title, settings.source_title_max_chars),
                    url=_bounded_text(clean_url, settings.source_url_max_chars),
                )
            )
            if len(found) >= settings.source_max:
                return found
    return found


def sanitize_research_output(topic: str, raw_report: str, settings: Settings) -> ResearchResponse:
    report = _bounded_text(raw_report, settings.report_max_chars)
    return ResearchResponse(
        topic=_bounded_text(topic, 512),
        report=report,
        sources=_extract_sources(report, settings),
        model_used=settings.local_llm,
        truncated=len(redact_text(raw_report)) > len(report),
        config={
            "search_api": "searxng",
            "fetch_full_page": False,
            "llm_provider": "ollama",
            "max_web_research_loops": settings.max_web_research_loops,
        },
    )


@dataclass(frozen=True)
class LocalDeepResearcherRunner:
    settings: Settings

    def _forced_config(self, max_loops: int | None = None) -> dict[str, object]:
        bounded_loops = self.settings.max_web_research_loops if max_loops is None else max(1, min(max_loops, 4))
        return {
            "search_api": "searxng",
            "fetch_full_page": False,
            "llm_provider": "ollama",
            "local_llm": self.settings.local_llm,
            "ollama_base_url": self.settings.ollama_base_url,
            "max_web_research_loops": bounded_loops,
        }

    def _force_environment(self, max_loops: int | None = None) -> None:
        config = self._forced_config(max_loops)
        os.environ["SEARCH_API"] = "searxng"
        os.environ["SEARXNG_URL"] = self.settings.searxng_url
        os.environ["FETCH_FULL_PAGE"] = "false"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["LOCAL_LLM"] = str(config["local_llm"])
        os.environ["OLLAMA_BASE_URL"] = str(config["ollama_base_url"])
        os.environ["MAX_WEB_RESEARCH_LOOPS"] = str(config["max_web_research_loops"])

    def run(self, topic: str, max_loops: int | None = None) -> ResearchResponse:
        self._force_environment(max_loops)
        try:
            from ollama_deep_researcher.graph import graph

            result = graph.invoke(
                {"research_topic": topic},
                config={"configurable": self._forced_config(max_loops)},
            )
        except Exception as exc:
            raise ResearchExecutionError(f"local deep researcher failed: {exc}") from exc

        raw_report = result.get("running_summary") if isinstance(result, dict) else None
        if not isinstance(raw_report, str) or not raw_report.strip():
            raise ResearchExecutionError("local deep researcher returned an empty report")
        return sanitize_research_output(topic, raw_report, self.settings)
