"""Interactive acquisition depth and the proactive requirements contract.

Two behaviors land together because they answer the same product question, "why did the
run not find it, and what would":

1. Acquisition follows pagination links on index pages (a search result page shows a
   fraction of its listings; the rest sit behind "next page") and records per-host
   obstacles (anti-bot blocks, fetch failures, thin client-rendered shells) instead of
   dropping them silently.
2. The report turns obstacles and evidence gaps into a deterministic ``requirements``
   list: what getting further requires and which approval unlocks it. The answer is
   never a bare cannot, and never offers CAPTCHA bypass.
"""

from __future__ import annotations

from datetime import UTC, datetime

from org_control.browser import BrowserExecutionError
from org_control.config import Settings
from org_control.research import run_research
from org_control.research.acquire import WebAcquisition, _pagination_links
from org_control.research.models import AcquisitionObstacle
from org_control.research.pipeline import _requirements
from org_control.research.planner import SubQuery
from org_control.research.report import format_report_text, report_payload
from org_control.research.spec import FieldSpec, ResearchSpec
from org_control.search import SearchExecutionError

NOW = datetime(2026, 6, 11, tzinfo=UTC)

LONG_PAGE = "Listing content with an address and rent details. " * 20


class FakeSearch:
    def __init__(self, by_query: dict[str, list[str]] | None = None):
        self.by_query = by_query or {}

    def search_web(self, query: str, limit: int = 5):
        if query == "fail":
            raise SearchExecutionError("boom")
        results = [{"url": url, "title": url, "content": ""} for url in self.by_query.get(query, [])]
        return {"query": query, "results": results[:limit], "truncated": False, "filtered_count": 0}


class FakeBrowser:
    def __init__(self, pages: dict[str, dict], fail_on: set[str] | None = None):
        self.pages = pages
        self.fail_on = fail_on or set()
        self.fetched: list[str] = []

    def extract_public_url(self, url: str, include_screenshot: bool = False):
        self.fetched.append(url)
        if url in self.fail_on:
            raise BrowserExecutionError("down")
        return self.pages.get(url, {"markdown": "", "text": "", "final_url": url})


def _acq(search: FakeSearch, browser: FakeBrowser, **settings_kw) -> WebAcquisition:
    return WebAcquisition(settings=Settings(**settings_kw), search=search, browser=browser, now=NOW)


# --- pagination links ----------------------------------------------------------------


def test_pagination_links_picks_same_site_page_params_and_next_text():
    links = [
        {"text": "Next", "url": "https://site.example/toronto?page=2"},
        {"text": "Listing", "url": "https://site.example/listing/123"},
        {"text": "Next", "url": "https://other.example/toronto?page=2"},
        {"text": "2", "url": "https://site.example/toronto/page/2"},
        {"text": "", "url": "https://site.example/toronto?page=3"},
    ]
    picked = _pagination_links(links, "https://site.example/toronto", cap=5)
    assert "https://site.example/toronto?page=2" in picked
    assert "https://site.example/toronto?page=3" in picked
    # Cross-site pagination and plain detail links are not pagination candidates.
    assert all("other.example" not in url for url in picked)
    assert all("/listing/123" not in url for url in picked)


def test_pagination_links_skip_self_and_respect_cap():
    links = [
        {"text": "Next", "url": "https://site.example/toronto?page=1"},
        {"text": "Next", "url": "https://site.example/toronto?page=2"},
        {"text": "Next", "url": "https://site.example/toronto?page=3"},
    ]
    picked = _pagination_links(links, "https://site.example/toronto?page=1", cap=1)
    assert picked == ["https://site.example/toronto?page=2"]


def test_fetch_fn_pools_pagination_links_for_the_next_round():
    index_url = "https://site.example/toronto"
    page_two = "https://site.example/toronto?page=2"
    browser = FakeBrowser(
        {
            index_url: {
                "markdown": LONG_PAGE,
                "final_url": index_url,
                "links": [{"text": "Next", "url": page_two}],
            },
            page_two: {"markdown": LONG_PAGE, "final_url": page_two, "links": []},
        }
    )
    acq = _acq(FakeSearch(), browser)
    docs = acq.fetch_fn([index_url])
    assert [doc.url for doc in docs] == [index_url]
    # The harvested page-2 link drains ahead of new search results next round.
    assert acq.search_fn([SubQuery(query="anything")]) [0] == page_two


# --- obstacles -----------------------------------------------------------------------


def test_fetch_fn_records_blocked_failed_and_thin_obstacles():
    blocked_url = "https://blocked.example/listing"
    down_url = "https://down.example/listing"
    thin_url = "https://thin.example/listing"
    empty_url = "https://empty.example/listing"
    browser = FakeBrowser(
        pages={
            blocked_url: {"markdown": "Access denied. Verify you are human.", "final_url": blocked_url},
            thin_url: {"markdown": "Loading...", "final_url": thin_url},
            empty_url: {"markdown": "", "text": "", "final_url": empty_url},
        },
        fail_on={down_url},
    )
    acq = _acq(FakeSearch(), browser)
    docs = acq.fetch_fn([blocked_url, down_url, thin_url, empty_url])

    kinds = {(item.host, item.kind) for item in acq.obstacles()}
    assert ("blocked.example", "bot_blocked") in kinds
    assert ("down.example", "fetch_failed") in kinds
    assert ("thin.example", "thin_content") in kinds
    assert ("empty.example", "thin_content") in kinds
    # Blocked and empty pages never become evidence; the thin page is kept as a lead.
    assert [doc.url for doc in docs] == [thin_url]


def test_obstacles_dedupe_by_host_and_kind():
    down_one = "https://down.example/a"
    down_two = "https://down.example/b"
    browser = FakeBrowser(pages={}, fail_on={down_one, down_two})
    acq = _acq(FakeSearch(), browser)
    acq.fetch_fn([down_one, down_two])
    assert acq.obstacles() == [AcquisitionObstacle(host="down.example", kind="fetch_failed")]


# --- requirements contract -----------------------------------------------------------


def _spec_with_required(*names: str) -> ResearchSpec:
    return ResearchSpec(
        objective="verified rentals",
        entity="rental listing",
        fields=[FieldSpec(name=name, required=True) for name in names],
    )


def test_requirements_offer_supervised_session_and_never_captcha_bypass():
    obstacles = [
        AcquisitionObstacle(host="blocked.example", kind="bot_blocked"),
        AcquisitionObstacle(host="thin.example", kind="thin_content"),
        AcquisitionObstacle(host="down.example", kind="fetch_failed"),
    ]
    requirements = _requirements(obstacles, [], _spec_with_required("rent", "gym"))

    joined = " ".join(requirements)
    assert "blocked.example" in joined
    assert "supervised browser session" in joined
    assert "step_up" in joined
    assert "CAPTCHA bypass is never attempted" in joined
    assert "thin.example" in joined
    assert "down.example" in joined
    assert "rent" in joined and "gym" in joined
    # The damage-prevention line: no requirement ever proposes evading a block.
    assert "bypass the captcha" not in joined.casefold().replace("never attempted", "")


def test_requirements_empty_when_nothing_blocked_and_nothing_missing():
    assert _requirements([], [], ResearchSpec(objective="x", entity="result", fields=[])) == []


def test_run_research_carries_requirements_into_report_payload_and_text():
    blocked_url = "https://blocked.example/listing"
    search = FakeSearch(by_query={"result": [blocked_url]})
    browser = FakeBrowser(
        {blocked_url: {"markdown": "Access denied. Verify you are human.", "final_url": blocked_url}}
    )
    acq = _acq(search, browser)
    report = run_research(
        "result",
        search_fn=acq.search_fn,
        fetch_fn=acq.fetch_fn,
        obstacles_fn=acq.obstacles,
        llm=None,
        settings=Settings(),
        now=NOW,
    )
    assert any("blocked.example" in item for item in report.requirements)

    payload = report_payload(report)
    assert any("supervised browser session" in item for item in payload["requirements"])

    text = format_report_text(payload)
    assert "To get further, this needs:" in text
    assert "blocked.example" in text


def test_run_research_without_obstacles_fn_emits_no_obstacle_requirements():
    report = run_research(
        "result",
        search_fn=lambda subqueries: [],
        fetch_fn=lambda urls: [],
        llm=None,
        settings=Settings(),
        now=NOW,
    )
    # Evidence-gap requirements (fields no fetched page stated) may still appear; what
    # must not appear without an obstacles_fn is any obstacle-derived line.
    joined = " ".join(report.requirements)
    assert "blocked by anti-bot" not in joined
    assert "could not be fetched" not in joined
    assert "served little readable content" not in joined
