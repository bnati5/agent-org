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

from org_control.config import Settings
from org_control.models import SearchResult


class SearchExecutionError(RuntimeError):
    pass


SECRET_QUERY_PATTERNS = [
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)\b(?:bearer\s+)?[A-Za-z0-9._\-]{24,}\.[A-Za-z0-9._\-]{24,}\.[A-Za-z0-9._\-]{16,}\b"),
]


def query_is_safe(query: str) -> tuple[bool, str]:
    clean_query = query.strip()
    if not clean_query:
        return False, "web_search query is required"
    if len(clean_query) > 512:
        return False, "web_search query is too long"
    if any(pattern.search(clean_query) for pattern in SECRET_QUERY_PATTERNS):
        return False, "web_search query appears to contain a secret"
    return True, "web_search query is bounded"


def _bounded_text(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _public_result_url(url: str) -> bool:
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
class SearchExecutor:
    settings: Settings

    def search_web(self, query: str, limit: int = 5) -> dict[str, Any]:
        is_safe, reason = query_is_safe(query)
        if not is_safe:
            raise SearchExecutionError(reason)
        bounded_limit = max(1, min(limit, self.settings.search_max_results))
        payload = self._call_provider(query.strip())
        raw_results = payload.get("results")
        if not isinstance(raw_results, list):
            raise SearchExecutionError("search provider returned invalid results")

        results: list[SearchResult] = []
        filtered_count = 0
        for item in raw_results:
            if not isinstance(item, dict):
                filtered_count += 1
                continue
            url = _bounded_text(item.get("url", ""), 1_000)
            if not _public_result_url(url):
                filtered_count += 1
                continue
            score_value = item.get("score")
            results.append(
                SearchResult(
                    title=_bounded_text(item.get("title", ""), 240),
                    url=url,
                    content=_bounded_text(item.get("content", ""), 600),
                    engine=_bounded_text(item.get("engine", ""), 80) or None,
                    score=float(score_value) if isinstance(score_value, (int, float)) else None,
                )
            )
            if len(results) >= bounded_limit:
                break

        return {
            "query": query.strip(),
            "results": [result.model_dump() for result in results],
            "truncated": len(raw_results) > len(results) or filtered_count > 0,
            "filtered_count": filtered_count,
        }

    def _call_provider(self, query: str) -> dict[str, Any]:
        params = urllib.parse.urlencode({"q": query, "format": "json"})
        url = f"{self.settings.search_provider_url.rstrip('/')}/search?{params}"
        request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.settings.search_timeout_seconds) as response:
                body = response.read(self.settings.search_response_max_bytes + 1)
                if len(body) > self.settings.search_response_max_bytes:
                    raise SearchExecutionError("search provider response exceeded the configured size limit")
                return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as error:
            raise SearchExecutionError("search provider returned invalid JSON") from error
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:240]
            raise SearchExecutionError(f"search provider rejected the request with HTTP {error.code}: {detail}") from error
        except urllib.error.URLError as error:
            raise SearchExecutionError(f"search provider is unreachable: {error.reason}") from error
        except TimeoutError as error:
            raise SearchExecutionError("search provider timed out") from error
