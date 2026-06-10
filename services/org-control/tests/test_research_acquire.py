from __future__ import annotations

from datetime import UTC, datetime

from org_control.browser import BrowserExecutionError
from org_control.config import Settings
from org_control.models import ActionProposalRequest, ActionRecord, PolicyDecision
from org_control.policies import evaluate_action_execution, evaluate_action_proposal
from org_control.research import FetchedDoc, run_research
from org_control.research.acquire import WebAcquisition
from org_control.research.planner import SubQuery
from org_control.search import SearchExecutionError

NOW = datetime(2026, 6, 9, tzinfo=UTC)


class FakeSearch:
    def __init__(self, by_query: dict[str, list[str]], fail_on: set[str] | None = None):
        self.by_query = by_query
        self.fail_on = fail_on or set()

    def search_web(self, query: str, limit: int = 5):
        if query in self.fail_on:
            raise SearchExecutionError("boom")
        results = [{"url": url, "title": url, "content": ""} for url in self.by_query.get(query, [])]
        return {"query": query, "results": results[:limit], "truncated": False, "filtered_count": 0}


class FakeBrowser:
    def __init__(self, pages: dict[str, dict], fail_on: set[str] | None = None):
        self.pages = pages
        self.fail_on = fail_on or set()

    def extract_public_url(self, url: str, include_screenshot: bool = False):
        if url in self.fail_on:
            raise BrowserExecutionError("down")
        return self.pages.get(url, {"markdown": "", "text": "", "final_url": url})


def _acq(search: FakeSearch, browser: FakeBrowser, **settings_kw) -> WebAcquisition:
    return WebAcquisition(settings=Settings(**settings_kw), search=search, browser=browser, now=NOW)


# --- search_fn ---------------------------------------------------------------------


def test_search_fn_dedupes_and_skips_failed_queries():
    search = FakeSearch(
        by_query={
            "rental A": ["https://site.example/1", "https://site.example/1/"],  # same after normalize
            "rental B": ["https://other.example/2"],
            "rental C": ["https://third.example/3"],
        },
        fail_on={"rental C"},
    )
    acq = _acq(search, FakeBrowser({}))
    urls = acq.search_fn(
        [SubQuery(query="rental A"), SubQuery(query="rental B"), SubQuery(query="rental C")]
    )
    assert urls == ["https://site.example/1", "https://other.example/2"]


def test_search_fn_respects_max_fetches_cap():
    search = FakeSearch(by_query={"q": [f"https://s.example/{i}" for i in range(20)]})
    acq = _acq(search, FakeBrowser({}), research_max_fetches=3)
    assert len(acq.search_fn([SubQuery(query="q")])) == 3


# --- fetch_fn ----------------------------------------------------------------------


def test_fetch_fn_builds_docs_and_stamps_fetched_at():
    browser = FakeBrowser(
        {
            "https://site.example/1": {
                "markdown": "456 Bright Ave. Rent is $2,550 per month.",
                "final_url": "https://site.example/1",
            }
        }
    )
    acq = _acq(FakeSearch({}), browser)
    docs = acq.fetch_fn(["https://site.example/1"])
    assert len(docs) == 1
    assert isinstance(docs[0], FetchedDoc)
    assert docs[0].fetched_at == NOW.isoformat()
    assert "Bright Ave" in docs[0].text


def test_fetch_fn_skips_empty_and_failed_pages():
    browser = FakeBrowser(
        pages={"https://ok.example/1": {"markdown": "real content here", "final_url": "https://ok.example/1"},
               "https://empty.example/2": {"markdown": "", "text": ""}},
        fail_on={"https://down.example/3"},
    )
    acq = _acq(FakeSearch({}), browser)
    docs = acq.fetch_fn(["https://ok.example/1", "https://empty.example/2", "https://down.example/3"])
    assert [doc.url for doc in docs] == ["https://ok.example/1"]


def test_acquisition_wires_into_run_research_end_to_end():
    search = FakeSearch(by_query={"result": ["https://site.example/1"]})
    browser = FakeBrowser(
        {
            "https://site.example/1": {
                "markdown": "Quiet studio. Rent is $1,900 per month. Source page.",
                "final_url": "https://site.example/1",
            }
        }
    )
    acq = _acq(search, browser, research_max_results=1)
    # No model: nothing should be falsely verified, but provenance must reflect the real fetch.
    report = run_research(
        "result",
        search_fn=acq.search_fn,
        fetch_fn=acq.fetch_fn,
        llm=None,
        settings=Settings(research_max_results=1),
        now=NOW,
    )
    assert report.provenance == ["https://site.example/1"]
    assert report.verified == []  # honest: no model means no extracted, verified values


# --- research_run policy -----------------------------------------------------------


def _approved_research(target: str) -> ActionRecord:
    now = datetime.now(UTC)
    return ActionRecord(
        action_id="00000000-0000-0000-0000-000000000009",
        request_id="req-research",
        created_at=now,
        updated_at=now,
        status="approved",
        proposer="org_control",
        department="research",
        action_type="research_run",
        target=target,
        description="Run grounded research.",
        risk="low",
        decision=PolicyDecision(allowed=True, reason="approved"),
        payload={},
    )


def test_research_run_proposal_is_auto_approved_for_safe_topic():
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="research_run",
            target="safe verified rentals near transit in a major city",
            description="Find verified rentals.",
            risk="low",
        )
    )
    assert decision.allowed is True
    assert decision.required_approval_level is None


def test_research_run_proposal_blocks_secret_bearing_topic():
    leaked = "1234567890" + ":" + ("A" * 35)
    decision = evaluate_action_proposal(
        ActionProposalRequest(
            action_type="research_run", target=leaked, description="x", risk="low"
        )
    )
    assert decision.allowed is False
    assert "secret" in decision.reason


def test_research_run_execution_allowed_for_safe_topic():
    decision = evaluate_action_execution(_approved_research("verified rentals near transit"))
    assert decision.allowed is True


def test_research_run_execution_blocks_secret_bearing_topic():
    leaked = "1234567890" + ":" + ("A" * 35)
    decision = evaluate_action_execution(_approved_research(leaked))
    assert decision.allowed is False
    assert "secret" in decision.reason
