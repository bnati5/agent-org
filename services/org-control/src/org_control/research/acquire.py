"""Real acquisition adapters: bind the pipeline's injected I/O to live infrastructure.

``run_research`` takes a ``search_fn`` and a ``fetch_fn``. In production those are backed by
the SearXNG ``SearchExecutor`` (discovery) and the isolated browser-worker ``BrowserExecutor``
(full-page extraction). This module is the only place the research pipeline touches the
network, and it touches it only through those two already-hardened, public-only executors.

Everything here is defensive: a failed search or a failed fetch drops that item and the run
continues, because partial coverage with honest gaps is the designed behavior, not an error.
The grounding guard downstream still validates every quote, so nothing acquired here can
become an unverified claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.research.grounding import normalize_url
from org_control.research.models import FetchedDoc
from org_control.research.planner import SubQuery
from org_control.search import SearchExecutionError, SearchExecutor


@dataclass
class WebAcquisition:
    settings: Settings
    search: SearchExecutor
    browser: BrowserExecutor
    now: datetime | None = None

    def _now_iso(self) -> str:
        return (self.now or datetime.now(UTC)).isoformat()

    def search_fn(self, subqueries: list[SubQuery]) -> list[str]:
        """Run each sub-query through SearXNG and return deduped public candidate URLs."""

        urls: list[str] = []
        seen: set[str] = set()
        per_query = self.settings.search_max_results
        for subquery in subqueries[: self.settings.research_max_subqueries]:
            try:
                data = self.search.search_web(subquery.query, limit=per_query)
            except SearchExecutionError:
                continue
            for result in data.get("results", []):
                url = str(result.get("url", "")).strip()
                key = normalize_url(url)
                if not key or key in seen:
                    continue
                seen.add(key)
                urls.append(url)
                if len(urls) >= self.settings.research_max_fetches:
                    return urls
        return urls

    def fetch_fn(self, urls: list[str]) -> list[FetchedDoc]:
        """Extract clean page text for each URL through the isolated browser worker."""

        fetched_at = self._now_iso()
        docs: list[FetchedDoc] = []
        for url in urls[: self.settings.research_max_fetches]:
            try:
                data = self.browser.extract_public_url(url)
            except BrowserExecutionError:
                continue
            text = str(data.get("markdown") or data.get("text") or "")
            if not text.strip():
                continue
            final_url = str(data.get("final_url") or url)
            docs.append(FetchedDoc(url=final_url, text=text, fetched_at=fetched_at, source_date=""))
        return docs


def build_web_acquisition(settings: Settings, *, now: datetime | None = None) -> WebAcquisition:
    return WebAcquisition(
        settings=settings,
        search=SearchExecutor(settings),
        browser=BrowserExecutor(settings),
        now=now,
    )
