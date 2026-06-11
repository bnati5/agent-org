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


# --- finding: index pages dead-end without link-following ----------------------------


def test_detail_links_picks_same_site_id_bearing_paths():
    from org_control.research.acquire import _detail_links

    links = [
        {"text": "Unit A", "url": "https://kijiji.example/v-apartments/toronto/2bed-gym/1700273001"},
        {"text": "Sign in", "url": "https://kijiji.example/login"},
        {"text": "Help", "url": "https://kijiji.example/help/contact"},
        {"text": "Other site", "url": "https://elsewhere.example/listing/99"},
        {"text": "Unit B", "url": "https://kijiji.example/v-apartments/toronto/condo-ac/1700273002"},
    ]
    picked = _detail_links(links, "https://kijiji.example/b-apartments/toronto/c37", cap=8)
    assert picked == [
        "https://kijiji.example/v-apartments/toronto/2bed-gym/1700273001",
        "https://kijiji.example/v-apartments/toronto/condo-ac/1700273002",
    ]


def test_acquisition_follows_index_links_in_the_next_round():
    index_doc = {
        "markdown": "Apartments For Rent in Toronto. Many listings.",
        "final_url": "https://kijiji.example/b-apartments/toronto/c37",
        "links": [
            {"text": "Unit A", "url": "https://kijiji.example/v-apartments/toronto/unit-a/111"},
        ],
    }
    detail_doc = {
        "markdown": "Unit A: 9 Real St.\nRent is $2,300 per month.\nPosted 2026-06-01.",
        "final_url": "https://kijiji.example/v-apartments/toronto/unit-a/111",
        "links": [],
    }

    class TwoLevelBrowser:
        def extract_public_url(self, url: str, include_screenshot: bool = False):
            return detail_doc if "v-apartments" in url else index_doc

    class IndexOnlySearch:
        def search_web(self, query: str, limit: int = 5):
            return {
                "query": query,
                "results": [{"url": "https://kijiji.example/b-apartments/toronto/c37", "title": "idx", "content": ""}],
                "truncated": False,
                "filtered_count": 0,
            }

    from org_control.research.planner import SubQuery

    acquisition = WebAcquisition(
        settings=Settings(), search=IndexOnlySearch(), browser=TwoLevelBrowser(), now=NOW
    )
    round1_urls = acquisition.search_fn([SubQuery(query="rentals toronto")])
    acquisition.fetch_fn(round1_urls)  # fetches the index page, harvesting its detail link
    round2_urls = acquisition.search_fn([SubQuery(query="rentals toronto")])
    # The harvested detail page leads round 2, ahead of repeated search results.
    assert round2_urls[0] == "https://kijiji.example/v-apartments/toronto/unit-a/111"
    docs = acquisition.fetch_fn([round2_urls[0]])
    assert "Rent is $2,300 per month" in docs[0].text


# --- finding: enrichment invented meta required fields --------------------------------


def test_meta_fields_are_dropped_from_enriched_specs():
    from org_control.research.spec import _coerce_fields

    fields = _coerce_fields(
        [
            {"name": "rent", "required": True},
            {"name": "verification_status", "required": True},
            {"name": "listing_url"},
            "confidence score",
            {"name": "address", "required": True},
        ]
    )
    names = [field.name for field in fields]
    assert names == ["rent", "address"]


# --- finding: same listing surfaced 3x (index multi-record + detail page) -------------


def test_duplicate_listings_are_deduped_across_index_and_detail():
    from org_control.research import verify_records

    def _rec(record_id: str, url: str) -> EvidenceRecord:
        return EvidenceRecord(
            record_id=record_id,
            primary_url=url,
            support_score=0.5,
            fields=[
                FieldClaim(field="rent", value="$2,299.00", support="quoted",
                           quote="Rent is $2,299.00", source_url=url),
                FieldClaim(field="bedrooms", value="2", support="quoted",
                           quote="2 bedrooms", source_url=url),
                FieldClaim(field="gym", value="Unknown", support="unknown"),
            ],
        )

    index_row = _rec("idx-1", "https://kijiji.example/b-apartments/toronto/c37")
    detail_page = _rec("det-1", "https://kijiji.example/v-apartments/toronto/unit/111")
    other = _rec("other", "https://kijiji.example/v-apartments/toronto/unit/222")
    other.fields[0] = FieldClaim(field="rent", value="$2,500", support="quoted",
                                 quote="Rent is $2,500", source_url=other.primary_url)

    results = verify_records([index_row, detail_page, other], settings=Settings())
    assert len(results) == 2  # identical quoted facts on one host collapse to one result


def test_format_report_text_surfaces_partially_verified_records():
    from org_control.research.report import format_report_text

    payload = {
        "objective": "find rentals",
        "verified": [],
        "could_not_verify": [
            {
                "title": "Two Bedroom at 9 Real St",
                "primary_url": "https://kijiji.example/v-apartments/unit/111",
                "fields": [
                    {"field": "rent", "value": "$2,299.00", "support": "quoted"},
                    {"field": "bedrooms", "value": "2", "support": "quoted"},
                    {"field": "gym", "value": "Unknown", "support": "unknown"},
                    {"field": "air_conditioning", "value": "Unknown", "support": "unknown"},
                ],
            },
            {
                "title": "Thin index page",
                "primary_url": "https://portal.example/search",
                "fields": [],
            },
        ],
        "coverage_notes": [],
        "questions_for_user": [],
    }
    text = format_report_text(payload)
    assert "Partially verified (1)" in text
    assert "rent: $2,299.00" in text
    assert "confirm before viewing: gym, air_conditioning" in text
    assert "Could not verify (1)" in text  # the thin page stays a bare lead
