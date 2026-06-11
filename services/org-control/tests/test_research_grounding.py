from __future__ import annotations

from datetime import UTC, datetime

from org_control.research import (
    EvidenceRecord,
    EvidenceSet,
    FetchedDoc,
    FieldClaim,
    GroundingGuard,
    apply_grounding_guard,
    normalize_url,
    quote_supported_by,
    strip_unevidenced_urls,
)

NOW = datetime(2026, 6, 9, tzinfo=UTC)

LISTING_TEXT = (
    "123 Real Street, Toronto. Rent is $2,500 per month. "
    "The unit has central air conditioning and an in-suite washer and dryer. "
    "Posted 2026-06-01."
)


def _evidence() -> EvidenceSet:
    return EvidenceSet(
        docs=[
            FetchedDoc(
                url="https://realsite.example/listing/123",
                text=LISTING_TEXT,
                fetched_at="2026-06-09T00:00:00Z",
                source_date="2026-06-01",
            )
        ]
    )


def _record(**overrides) -> EvidenceRecord:
    base = {
        "record_id": "rec-1",
        "title": "Test listing",
        "primary_url": "https://realsite.example/listing/123",
        "fields": [],
    }
    base.update(overrides)
    return EvidenceRecord(**base)


# --- normalize_url -----------------------------------------------------------------


def test_normalize_url_is_scheme_and_www_and_slash_agnostic():
    canonical = normalize_url("https://www.Realsite.example/listing/123/")
    assert normalize_url("http://realsite.example/listing/123") == canonical
    assert normalize_url("https://realsite.example/listing/123#photos") == canonical
    assert normalize_url("https://realsite.example:443/listing/123") == canonical


def test_normalize_url_rejects_non_http_and_blank():
    assert normalize_url("ftp://realsite.example/x") == ""
    assert normalize_url("not a url") == ""
    assert normalize_url("") == ""


def test_normalize_url_keeps_query_because_listings_depend_on_it():
    a = normalize_url("https://site.example/search?id=1")
    b = normalize_url("https://site.example/search?id=2")
    assert a != b


# --- quote_supported_by ------------------------------------------------------------


def test_quote_supported_by_is_whitespace_and_case_insensitive():
    assert quote_supported_by("rent is $2,500 PER month", LISTING_TEXT)
    assert quote_supported_by("central   air\nconditioning", LISTING_TEXT)


def test_quote_supported_by_rejects_absent_or_trivial_quotes():
    assert not quote_supported_by("rooftop infinity pool", LISTING_TEXT)
    assert not quote_supported_by("the", LISTING_TEXT)  # below min length
    assert not quote_supported_by("", LISTING_TEXT)


# --- grounding guard rules ---------------------------------------------------------


def test_drops_record_whose_primary_url_was_never_fetched():
    fabricated = _record(record_id="fake", primary_url="https://www.realtor.ca/...")
    result = apply_grounding_guard([fabricated], _evidence(), now=NOW)
    assert result.kept == []
    assert result.dropped == [("fake", "primary_url not in evidence set")]


def test_keeps_quoted_field_with_real_quote():
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://realsite.example/listing/123",
            )
        ]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    rent = kept.field_map()["rent"]
    assert rent.support == "quoted"
    assert rent.value == "$2,500/month"
    # Dates are backfilled from the fetched doc.
    assert rent.fetched_at == "2026-06-09T00:00:00Z"
    assert rent.source_date == "2026-06-01"


def test_downgrades_quoted_field_when_quote_not_in_source():
    record = _record(
        fields=[
            FieldClaim(
                field="gym",
                value="Excellent gym with squat racks",
                support="quoted",
                quote="full gym with squat racks and cable machines",
                source_url="https://realsite.example/listing/123",
            )
        ]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    gym = kept.field_map()["gym"]
    assert gym.support == "unknown"
    assert gym.value == "Unknown"
    assert gym.quote == ""


def test_downgrades_quoted_field_when_source_url_not_in_evidence():
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://other.example/made-up",
            )
        ]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    assert kept.field_map()["rent"].support == "unknown"


def test_inferred_field_must_be_tethered_to_a_fetched_source():
    tethered = FieldClaim(
        field="ac",
        value="Yes",
        support="inferred",
        source_url="https://realsite.example/listing/123",
    )
    untethered = FieldClaim(
        field="parking",
        value="Yes",
        support="inferred",
        source_url="https://nowhere.example/x",
    )
    kept = apply_grounding_guard([_record(fields=[tethered, untethered])], _evidence(), now=NOW).kept[0]
    fields = kept.field_map()
    assert fields["ac"].support == "inferred"
    assert fields["parking"].support == "unknown"
    assert fields["parking"].value == "Unknown"


def test_unknown_support_is_forced_to_unknown_value():
    record = _record(
        fields=[FieldClaim(field="view", value="Stunning lake view", support="unknown")]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    assert kept.field_map()["view"].value == "Unknown"


def test_missing_required_field_becomes_flagged_unknown():
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://realsite.example/listing/123",
            )
        ]
    )
    kept = apply_grounding_guard(
        [record], _evidence(), required_fields=["rent", "bedroom_window"], now=NOW
    ).kept[0]
    window = kept.field_map()["bedroom_window"]
    assert window.value == "Unknown"
    assert window.support == "unknown"
    assert "missing_required" in kept.flags


def test_support_score_is_share_of_quoted_fields():
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://realsite.example/listing/123",
            ),
            FieldClaim(
                field="ac",
                value="Yes",
                support="quoted",
                quote="central air conditioning",
                source_url="https://realsite.example/listing/123",
            ),
            FieldClaim(field="view", value="great", support="unknown"),
        ]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    assert kept.support_score == round(2 / 3, 3)
    assert "single_source" in kept.flags  # one fetched source backs every field
    assert "no_quoted_fields" not in kept.flags


def test_no_quoted_fields_flag_when_nothing_is_quoted():
    record = _record(fields=[FieldClaim(field="view", value="x", support="unknown")])
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    assert "no_quoted_fields" in kept.flags


# --- freshness ---------------------------------------------------------------------


def test_freshness_fresh_when_source_date_recent():
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://realsite.example/listing/123",
            )
        ]
    )
    kept = apply_grounding_guard([record], _evidence(), now=NOW).kept[0]
    assert kept.freshness == "fresh"


def test_freshness_stale_when_source_date_outside_window():
    evidence = EvidenceSet(
        docs=[
            FetchedDoc(
                url="https://realsite.example/listing/123",
                text=LISTING_TEXT,
                fetched_at="2026-01-01T00:00:00Z",
                source_date="2025-12-01",
            )
        ]
    )
    record = _record(
        fields=[
            FieldClaim(
                field="rent",
                value="$2,500/month",
                support="quoted",
                quote="Rent is $2,500 per month",
                source_url="https://realsite.example/listing/123",
            )
        ]
    )
    kept = apply_grounding_guard([record], evidence, now=NOW).kept[0]
    assert kept.freshness == "stale"


def test_freshness_unknown_when_no_dates_present():
    evidence = EvidenceSet(
        docs=[FetchedDoc(url="https://realsite.example/listing/123", text=LISTING_TEXT)]
    )
    record = _record(fields=[FieldClaim(field="view", value="x", support="unknown")])
    kept = apply_grounding_guard([record], evidence, now=NOW).kept[0]
    assert kept.freshness == "unknown"


# --- prose link stripping ----------------------------------------------------------


def test_strip_unevidenced_urls_removes_only_unfetched_links():
    prose = (
        "See https://realsite.example/listing/123 for the real unit, "
        "and https://www.realtor.ca/... for an invented one."
    )
    cleaned = strip_unevidenced_urls(prose, _evidence())
    assert "https://realsite.example/listing/123" in cleaned
    assert "https://www.realtor.ca/..." not in cleaned
    assert "[unverified link removed]" in cleaned


# --- regression: the rental incident ----------------------------------------------


def test_rental_incident_regression_fabricated_listing_cannot_survive():
    """Reproduce the 2026-06-09 failure: a confident, fully-specified, invented listing.

    Every field is asserted with quotes that do not exist on a page that was never
    fetched. The guard must drop it entirely rather than let it reach the user.
    """

    fabricated = EvidenceRecord(
        record_id="riverside",
        title="Riverside Condominiums",
        primary_url="https://www.realtor.ca/...",
        fields=[
            FieldClaim(field="address", value="123 St. Clair Ave W", support="quoted",
                       quote="123 St. Clair Ave W", source_url="https://www.realtor.ca/..."),
            FieldClaim(field="rent", value="$2,495", support="quoted",
                       quote="Rent $2,495", source_url="https://www.realtor.ca/..."),
            FieldClaim(field="gym", value="Excellent", support="quoted",
                       quote="excellent gym", source_url="https://www.realtor.ca/..."),
        ],
    )
    result = apply_grounding_guard([fabricated], _evidence(), now=NOW)
    assert result.kept == []
    assert result.dropped and result.dropped[0][0] == "riverside"


def test_real_listing_keeps_quoted_and_marks_the_rest_unknown():
    record = _record(
        fields=[
            FieldClaim(field="rent", value="$2,500/month", support="quoted",
                       quote="Rent is $2,500 per month",
                       source_url="https://realsite.example/listing/123"),
            FieldClaim(field="ac", value="Yes", support="quoted",
                       quote="central air conditioning",
                       source_url="https://realsite.example/listing/123"),
            # Confident but unsupported: must not survive as a real value.
            FieldClaim(field="gym", value="Excellent gym, squat racks", support="quoted",
                       quote="state of the art fitness center",
                       source_url="https://realsite.example/listing/123"),
        ]
    )
    kept = apply_grounding_guard(
        [record], _evidence(), required_fields=["rent", "ac", "gym", "ttc_time"], now=NOW
    ).kept[0]
    fields = kept.field_map()
    assert fields["rent"].support == "quoted"
    assert fields["ac"].support == "quoted"
    assert fields["gym"].value == "Unknown"  # unsupported claim downgraded
    assert fields["ttc_time"].value == "Unknown"  # required-but-missing
    assert "missing_required" in kept.flags
