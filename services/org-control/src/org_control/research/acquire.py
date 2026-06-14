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

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from org_control.browser import BrowserExecutionError, BrowserExecutor
from org_control.config import Settings
from org_control.research.grounding import normalize_url
from org_control.research.models import AcquisitionObstacle, FetchedDoc, ObstacleKind
from org_control.research.planner import SubQuery
from org_control.research.trace import ResearchTrace
from org_control.search import SearchExecutionError, SearchExecutor

_ISO_DATE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_MONTH_DATE = re.compile(
    r"\b(?:posted|updated|listed|published)(?:\s+on)?\s*:?\s*"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(\d{1,2}),?\s+(20\d{2})",
    re.IGNORECASE,
)
_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


_BLOCK_PHRASES = (
    "your request cannot be processed",
    "request has been blocked",
    "access denied",
    "verify you are human",
    "verify that you are human",
    "are you a robot",
    "unusual traffic",
    "enable javascript and cookies",
    "attention required! | cloudflare",
    "pardon our interruption",
    "captcha",
)


def page_is_blocked(text: str) -> bool:
    """Detect anti-bot interstitials so they never become evidence.

    Observed live 2026-06-10: a CAPREIT block page ("Sorry <ip>, your request cannot be
    processed") was fetched as if it were a listing page. Block pages lead with their message,
    so only the head of the text is checked, with precise phrases to avoid false positives on
    real listing content. The honest response to a blocked source is a coverage gap, never a
    record.
    """

    head = " ".join(str(text or "")[:2_000].split()).casefold()
    return any(phrase in head for phrase in _BLOCK_PHRASES)


def extract_source_date(text: str) -> str:
    """Best-effort, deterministic source date from page text.

    Prefers an explicitly labeled posted/updated date, then falls back to the first ISO date
    on the page. Returns an ISO date string or "" so freshness can degrade honestly to
    fetched_at when a page exposes no date at all.
    """

    sample = str(text or "")[:20_000]
    labeled = _MONTH_DATE.search(sample)
    if labeled:
        month = _MONTHS[labeled.group(1).lower()]
        day = int(labeled.group(2))
        year = int(labeled.group(3))
        try:
            return datetime(year, month, day, tzinfo=UTC).date().isoformat()
        except ValueError:
            pass
    iso = _ISO_DATE.search(sample)
    return iso.group(1) if iso else ""


_LINK_PATH_BLOCKLIST = (
    "login",
    "signin",
    "signup",
    "register",
    "account",
    "help",
    "terms",
    "privacy",
    "policy",
    "contact",
    "about",
    "careers",
    "cookie",
    "/search",
)


def _detail_links(raw_links: object, page_url: str, cap: int) -> list[str]:
    """Pick same-site links that look like per-result detail pages, not navigation.

    Aggregator index pages (the normal output of a web search for listings) name their
    detail pages with deeper, id-bearing paths. Following those is how a run gets from
    "33 candidates on index pages, nothing verifiable" to pages that actually state rent,
    address, and amenities.
    """

    base_host = normalize_url(page_url).split("/", 1)[0].split("?", 1)[0]
    base_depth = normalize_url(page_url).count("/")
    picked: list[str] = []
    seen: set[str] = set()
    if not isinstance(raw_links, list):
        return picked
    for item in raw_links:
        url = str(item.get("url", "")).strip() if isinstance(item, dict) else str(item or "").strip()
        key = normalize_url(url)
        if not key or key in seen:
            continue
        host = key.split("/", 1)[0].split("?", 1)[0]
        if host != base_host:
            continue
        path = key[len(host):]
        lowered = path.casefold()
        if any(token in lowered for token in _LINK_PATH_BLOCKLIST):
            continue
        deeper = key.count("/") > base_depth
        has_id = any(ch.isdigit() for ch in path)
        if not (deeper or has_id):
            continue
        seen.add(key)
        picked.append(url)
        if len(picked) >= cap:
            break
    return picked


_PAGINATION_URL = re.compile(r"(?:[?&](?:page|p|pg|start|offset)=\d+|/page[/-]\d+)", re.IGNORECASE)
_PAGINATION_TEXT = {"next", "next page", "more", "more results", "load more", ">", ">>"}

# Below this many characters a fetched page almost certainly rendered a shell without its
# data (client-side app, consent wall, or soft block); the page is still used, but the
# host is reported as an obstacle so the requirements section can say what would fix it.
_THIN_DOC_CHARS = 400


def _pagination_links(raw_links: object, page_url: str, cap: int) -> list[str]:
    """Pick same-site pagination links so an index page yields its later result pages.

    A search result page usually shows 10 to 25 of hundreds of listings; the rest sit
    behind "next page" links. ``normalize_url`` keeps query strings, so ``?page=2``
    candidates dedupe as distinct pages.
    """

    base_host = normalize_url(page_url).split("/", 1)[0].split("?", 1)[0]
    page_key = normalize_url(page_url)
    picked: list[str] = []
    seen: set[str] = set()
    if not isinstance(raw_links, list):
        return picked
    for item in raw_links:
        if isinstance(item, dict):
            url = str(item.get("url", "")).strip()
            text = " ".join(str(item.get("text", "")).split()).casefold()
        else:
            url = str(item or "").strip()
            text = ""
        key = normalize_url(url)
        if not key or key in seen or key == page_key:
            continue
        host = key.split("/", 1)[0].split("?", 1)[0]
        if host != base_host:
            continue
        if not (_PAGINATION_URL.search(url) or text in _PAGINATION_TEXT):
            continue
        seen.add(key)
        picked.append(url)
        if len(picked) >= cap:
            break
    return picked


@dataclass
class WebAcquisition:
    settings: Settings
    search: SearchExecutor
    browser: BrowserExecutor
    now: datetime | None = None
    # Optional run telemetry. Individual searches and page fetches are the slow network
    # steps of a run (a fetch can take 45s), so each gets a live progress event.
    trace: ResearchTrace | None = None

    def __post_init__(self) -> None:
        # Detail links discovered on fetched index pages, drained by the next search round.
        self._link_pool: list[str] = []
        self._pooled_seen: set[str] = set()
        self._obstacles: list[AcquisitionObstacle] = []
        self._obstacle_keys: set[tuple[str, str]] = set()

    def _now_iso(self) -> str:
        return (self.now or datetime.now(UTC)).isoformat()

    def _emit(self, stage: str, **detail) -> None:
        if self.trace is not None:
            self.trace.emit(stage, **detail)

    def _note_obstacle(self, url: str, kind: ObstacleKind) -> None:
        host = normalize_url(url).split("/", 1)[0].split("?", 1)[0]
        if not host:
            return
        self._emit("fetch_obstacle", host=host, kind=kind)
        key = (host, kind)
        if key in self._obstacle_keys or len(self._obstacles) >= 12:
            return
        self._obstacle_keys.add(key)
        self._obstacles.append(AcquisitionObstacle(host=host, kind=kind))

    def obstacles(self) -> list[AcquisitionObstacle]:
        """What blocked acquisition this run, for the report's requirements section."""

        return list(self._obstacles)

    def _pool_links(self, links: list[str]) -> None:
        for link in links:
            link_key = normalize_url(link)
            if link_key and link_key not in self._pooled_seen:
                self._pooled_seen.add(link_key)
                self._link_pool.append(link)

    def search_fn(self, subqueries: list[SubQuery]) -> list[str]:
        """Return candidate URLs: discovered detail links first, then SearXNG results.

        Detail pages harvested from already-fetched index pages are the highest-value
        candidates a corrective round can fetch, so they drain ahead of new searches.
        """

        urls: list[str] = []
        seen: set[str] = set()
        while self._link_pool and len(urls) < self.settings.research_max_fetches:
            url = self._link_pool.pop(0)
            key = normalize_url(url)
            if key and key not in seen:
                seen.add(key)
                urls.append(url)
        per_query = self.settings.search_max_results
        bounded = subqueries[: self.settings.research_max_subqueries]
        for index, subquery in enumerate(bounded, start=1):
            self._emit("search_query", query=index, of=len(bounded), purpose=subquery.purpose)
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
        bounded = urls[: self.settings.research_max_fetches]
        for index, url in enumerate(bounded, start=1):
            # Emitted before the fetch so live progress names the page being waited on.
            self._emit(
                "fetch_page",
                page=index,
                of=len(bounded),
                host=normalize_url(url).split("/", 1)[0].split("?", 1)[0],
            )
            try:
                data = self.browser.extract_public_url(url)
            except BrowserExecutionError:
                self._note_obstacle(url, "fetch_failed")
                continue
            text = str(data.get("markdown") or data.get("text") or "")
            final_url = str(data.get("final_url") or url)
            if page_is_blocked(text):
                self._note_obstacle(final_url, "bot_blocked")
                continue
            if not text.strip():
                self._note_obstacle(final_url, "thin_content")
                continue
            if len(text.strip()) < _THIN_DOC_CHARS:
                # Keep the page (a thin page can still verify a field) but report the host
                # so the requirements section can offer a supervised session.
                self._note_obstacle(final_url, "thin_content")
            self._pool_links(_detail_links(data.get("links"), final_url, cap=8))
            self._pool_links(_pagination_links(data.get("links"), final_url, cap=2))
            docs.append(
                FetchedDoc(
                    url=final_url,
                    text=text,
                    fetched_at=fetched_at,
                    source_date=extract_source_date(text),
                )
            )
        return docs


def build_web_acquisition(
    settings: Settings,
    *,
    search: SearchExecutor | None = None,
    browser: BrowserExecutor | None = None,
    now: datetime | None = None,
    trace: ResearchTrace | None = None,
) -> WebAcquisition:
    return WebAcquisition(
        settings=settings,
        search=search if search is not None else SearchExecutor(settings),
        browser=browser if browser is not None else BrowserExecutor(settings),
        now=now,
        trace=trace,
    )
