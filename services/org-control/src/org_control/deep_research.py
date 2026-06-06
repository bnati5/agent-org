from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from org_control.audit import redact_text
from org_control.config import Settings
from org_control.search import query_is_safe


class DeepResearchExecutionError(RuntimeError):
    pass


class DeepResearchSource(BaseModel):
    title: str = ""
    url: str


class DeepResearchWorkerResponse(BaseModel):
    topic: str
    report: str
    sources: list[DeepResearchSource] = Field(default_factory=list)
    model_used: str
    engine_version: str = "local_deep_researcher"
    truncated: bool = False
    config: dict[str, str | int | bool] = Field(default_factory=dict)


DEFAULT_NEXT_ACTIONS = (
    "Verify the claim against at least one independent source.",
    "Define a one-hour no-money validation experiment.",
    "Propose any account creation or posting as a supervised action.",
)


def _bounded_text(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", redact_text(str(value or "")))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _public_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    if not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.hostname.lower() in {"localhost", "host.docker.internal"}:
        return False
    try:
        address = ip_address(parsed.hostname)
    except ValueError:
        return True
    return address.is_global


@dataclass(frozen=True)
class DeepResearchExecutor:
    settings: Settings

    def scan(self, *, topic: str, max_leads: int, request_id: str, department: str) -> dict[str, Any]:
        is_safe, reason = query_is_safe(topic)
        if not is_safe:
            raise DeepResearchExecutionError(reason)
        bounded_max_leads = max(1, min(max_leads, self.settings.discovery_max_leads))
        payload = json.dumps(
            {
                "topic": topic.strip(),
                "max_loops": self.settings.deep_research_max_loops,
            }
        ).encode("utf-8")
        worker = self._call_worker(payload)
        return self._map_worker_response(
            worker,
            topic=topic.strip(),
            max_leads=bounded_max_leads,
            request_id=request_id,
            department=department,
        )

    def _call_worker(self, payload: bytes) -> DeepResearchWorkerResponse:
        request = urllib.request.Request(
            urllib.parse.urljoin(self.settings.deep_research_worker_url.rstrip("/") + "/", "v1/research"),
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.deep_research_worker_timeout_seconds) as response:
                body = response.read(self.settings.deep_research_worker_response_max_bytes + 1)
                if len(body) > self.settings.deep_research_worker_response_max_bytes:
                    raise DeepResearchExecutionError("deep research worker response exceeded the configured size limit")
                decoded = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as error:
            raise DeepResearchExecutionError("deep research worker returned invalid JSON") from error
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:240]
            raise DeepResearchExecutionError(f"deep research worker rejected the request with HTTP {error.code}: {detail}") from error
        except urllib.error.URLError as error:
            raise DeepResearchExecutionError(f"deep research worker is unreachable: {error.reason}") from error
        except TimeoutError as error:
            raise DeepResearchExecutionError("deep research worker timed out") from error
        try:
            return DeepResearchWorkerResponse.model_validate(decoded)
        except Exception as error:
            raise DeepResearchExecutionError("deep research worker returned an invalid response shape") from error

    def _map_worker_response(
        self,
        worker: DeepResearchWorkerResponse,
        *,
        topic: str,
        max_leads: int,
        request_id: str,
        department: str,
    ) -> dict[str, Any]:
        report = _bounded_text(worker.report, self.settings.discovery_report_max_chars)
        public_sources = [source for source in worker.sources if _public_url(source.url)]
        sources = []
        leads = []
        for index, source in enumerate(public_sources[:max_leads]):
            url = _bounded_text(source.url, 1_000)
            title = _bounded_text(source.title or url, 240)
            sources.append(url)
            leads.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": report[: self.settings.discovery_lead_snippet_max_chars],
                    "triage": "local deep researcher cited this source",
                    "score": max(0.0, 1.0 - (index * 0.08)),
                }
            )
        candidates = self._candidates(topic, report, leads)
        return {
            "topic": _bounded_text(topic, 512),
            "report": report,
            "candidates": candidates,
            "leads": leads,
            "sources": sources,
            "stages": [{"worker": "local_deep_researcher", "model_used": worker.model_used}],
            "model_used": worker.model_used,
            "engine_used": "local_deep_researcher",
            "truncated": worker.truncated or len(worker.report) > len(report),
            "metadata": {
                "engine_version": worker.engine_version,
                "request_id": request_id,
                "department": department,
            },
        }

    def _candidates(self, topic: str, report: str, leads: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cap = self.settings.discovery_lead_snippet_max_chars
        if not leads:
            return [
                {
                    "title": f"Research follow-up: {topic}"[:180],
                    "summary": report[:cap],
                    "score": 45,
                    "time_to_test": "same day",
                    "cost": "free to validate",
                    "legality": "public research only; no account, money, or messaging action proposed",
                    "risk": "medium",
                    "evidence": [report[:cap]] if report else [],
                    "source_urls": [],
                    "next_actions": list(DEFAULT_NEXT_ACTIONS),
                }
            ]
        candidates: list[dict[str, Any]] = []
        for index, lead in enumerate(leads[:5]):
            score = max(50, 78 - (index * 6))
            candidates.append(
                {
                    "title": (lead.get("title") or topic)[:180],
                    "summary": report[:cap],
                    "score": score,
                    "time_to_test": "same day",
                    "cost": "free to validate",
                    "legality": "public research only; no account, money, or messaging action proposed",
                    "risk": "low",
                    "evidence": [lead.get("snippet", "")[:cap]] if lead.get("snippet") else [],
                    "source_urls": [lead["url"]] if lead.get("url") else [],
                    "next_actions": list(DEFAULT_NEXT_ACTIONS),
                }
            )
        return candidates
