"""Regression tests for defects found by the first LIVE end-to-end run (2026-06-10).

The live smoke (qwen3:8b, real SearXNG and browser-worker) surfaced two failure classes the
offline suite could not: a bot-block page earned a "verified" verdict off five quoted
"Unknown" values, and anti-bot interstitials entered the evidence set as if they were
sources. These tests reproduce both and must never regress.
"""

from __future__ import annotations

from datetime import UTC, datetime

from org_control.browser import BrowserExecutionError
from org_control.config import Settings
from org_control.research import (
    EvidenceRecord,
    EvidenceSet,
    FetchedDoc,
    FieldClaim,
    apply_grounding_guard,
    page_is_blocked,
    verify_records,
)
from org_control.research.acquire import WebAcquisition
from org_control.research.grounding import value_is_unknownish

NOW = datetime(2026, 6, 9, tzinfo=UTC)

BLOCK_PAGE_TEXT = (
    "Sorry 134.128.211.121 , your request cannot be processed. For security reasons it was "
    "blocked and logged. If you believe this is an error contact support."
)


# --- finding: quoted-Unknown laundering earned a verified verdict -------------------


def test_unknownish_values_are_recognized():
    assert value_is_unknownish("Unknown")
    assert value_is_unknownish("  n/a ")
    assert value_is_unknownish("Not specified")
    assert value_is_unknownish("")
    assert not value_is_unknownish("$2,500/month")
    assert not value_is_unknownish("Yes")


def test_quoted_unknown_values_earn_no_support_and_cannot_verify():
    """Reproduce the live failure: 5 fields, each value 'Unknown' with a real page quote."""

    doc = FetchedDoc(
        url="https://capreit.example/apartments-for-rent/",
        text=BLOCK_PAGE_TEXT,
        fetched_at="2026-06-09T00:00:00Z",
    )
    record = EvidenceRecord(
        record_id="blocked",
        title="Sorry 134.128.211.121 , your request cannot be processed.",
        primary_url=doc.url,
        fields=[
            FieldClaim(
                field=name,
                value="Unknown",
                support="quoted",
                quote="your request cannot be processed",
                source_url=doc.url,
            )
            for name in ("price", "bedrooms", "amenities", "location", "availability")
        ],
    )
    guarded = apply_grounding_guard(
        [record], EvidenceSet(docs=[doc]), required_fields=["price"], now=NOW
    )
    kept = guarded.kept[0]
    assert kept.support_score == 0.0
    assert all(claim.support == "unknown" for claim in kept.fields)

    verdicts = verify_records(guarded.kept, settings=Settings())
    assert verdicts[0].verdict == "rejected"  # never "verified"


# --- finding: anti-bot pages entered the evidence set -------------------------------


def test_page_is_blocked_detects_interstitials_not_listings():
    assert page_is_blocked(BLOCK_PAGE_TEXT)
    assert page_is_blocked("Attention Required! | Cloudflare. Please complete the CAPTCHA.")
    assert page_is_blocked("Access Denied. You don't have permission to access this resource.")
    assert page_is_blocked("Pardon our interruption. Verify you are human to continue.")
    real_listing = (
        "456 Bright Ave, Toronto. Rent is $2,550 per month. Central air conditioning, "
        "in-suite laundry, gym with squat racks. Posted 2026-06-01."
    )
    assert not page_is_blocked(real_listing)


def test_fetch_fn_drops_blocked_pages():
    class BlockingBrowser:
        def extract_public_url(self, url: str, include_screenshot: bool = False):
            if "blocked" in url:
                return {"markdown": BLOCK_PAGE_TEXT, "final_url": url}
            return {"markdown": "Real content. Rent is $2,000 per month.", "final_url": url}

    class NoSearch:
        def search_web(self, query: str, limit: int = 5):
            raise BrowserExecutionError("unused")

    acquisition = WebAcquisition(
        settings=Settings(), search=NoSearch(), browser=BlockingBrowser(), now=NOW
    )
    docs = acquisition.fetch_fn(
        ["https://blocked.example/page", "https://ok.example/listing"]
    )
    assert [doc.url for doc in docs] == ["https://ok.example/listing"]
