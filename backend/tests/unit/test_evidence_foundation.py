"""Unit tests for Checkpoint A: Canonical Evidence Foundation & Research Evidence Propagation."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from planmytravel.ai.research.engine import (
    apply_booking_selection,
    assemble_research,
    merge_sources,
    recompute_pricing_only,
    remap_content_source_ids,
)
from planmytravel.ai.research.sources import source_id_for_url
from planmytravel.ai.research.synthesis import prune_schema_node
from planmytravel.planning.evidence import (
    build_source_lookup,
    deduplicate_canonical_sources,
    normalize_evidence_url,
    sanitize_message_citations,
    validate_evidence_refs,
)
from planmytravel.planning.money import FXRate, FXRateTable
from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
    EvidenceSourceType,
    EvidenceTrustLevel,
)
from planmytravel.schemas.requirements import Budget, TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationArea,
    Attraction,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetDraft,
    HotelOption,
    PracticalInfo,
    PriceScope,
    ResearchDraft,
    ResearchSource,
    RestaurantRecommendation,
    SourceCategory,
    SourceUsage,
    Transportation,
    TransportRouteOption,
    VerificationStatus,
)


def _ts() -> datetime:
    return datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def test_normalize_evidence_url_rejects_unsafe_and_strips_tracking() -> None:
    assert normalize_evidence_url("javascript:alert(1)") is None
    assert normalize_evidence_url("data:text/html,hi") is None
    assert normalize_evidence_url("file:///etc/passwd") is None
    assert normalize_evidence_url("http://user:pass@example.com/a") is None
    assert normalize_evidence_url("http://localhost:8000/test") is None
    assert normalize_evidence_url("http://127.0.0.1/admin") is None
    assert normalize_evidence_url("http://192.168.1.5/path") is None

    clean = normalize_evidence_url(
        "https://www.Japan-Guide.com/e/e2164.html/?utm_source=x&fbclid=y&lang=en"
    )
    assert clean == "https://www.japan-guide.com/e/e2164.html?lang=en"


def test_deduplicate_canonical_sources_and_trust_classification() -> None:
    s_gov_a = {
        "id": "old-1",
        "title": "Japan Travel",
        "url": "https://www.japan.travel/en/spot/1/?utm_medium=cpc",
        "category": "official_tourism",
        "verification": "verified",
        "confidence": 0.9,
        "retrieved_at": _ts(),
    }
    s_gov_b = {
        "id": "old-2",
        "title": "Official Japan Travel Guide — Kyoto",
        "url": "https://www.japan.travel/en/spot/1",
        "category": "official_tourism",
        "verification": "unverified",
        "confidence": 0.6,
        "retrieved_at": _ts(),
    }
    s_blog = {
        "id": "old-3",
        "title": "Reddit Kyoto Thread",
        "url": "https://www.reddit.com/r/JapanTravel/comments/abc",
        "category": "blog_or_news",
        "verification": "unverified",
        "confidence": 0.4,
        "retrieved_at": _ts(),
    }

    deduped, aliases = deduplicate_canonical_sources([s_gov_a, s_gov_b, s_blog])
    assert len(deduped) == 2
    assert aliases["old-1"] == aliases["old-2"]
    assert deduped[0].id == source_id_for_url("https://www.japan.travel/en/spot/1")
    assert deduped[0].trust_level == EvidenceTrustLevel.HIGH
    assert deduped[0].source_type == EvidenceSourceType.OFFICIAL_TOURISM
    assert deduped[0].verification == "verified"
    assert deduped[1].source_type == EvidenceSourceType.BLOG_OR_SOCIAL
    assert deduped[1].trust_level == EvidenceTrustLevel.LOW


def test_validate_evidence_refs_never_attaches_unrelated_source() -> None:
    src = EvidenceSource(
        id="s1111111111",
        title="Tokyo Guide",
        url="https://www.japan-guide.com/e/e2164.html",
        domain="japan-guide.com",
        source_type=EvidenceSourceType.OFFICIAL_TOURISM,
        trust_level=EvidenceTrustLevel.HIGH,
        verification="verified",
        retrieved_at=_ts(),
    )
    refs = [
        EvidenceRef(
            claim_type=EvidenceClaimType.PRICE,
            claim_key="price",
            claim_text="Ticket ¥1000",
            source_id="s9999999999",  # hallucinated/stale
            status=EvidenceCoverageStatus.VERIFIED,
        ),
        EvidenceRef(
            claim_type=EvidenceClaimType.FACT,
            claim_key="overview",
            claim_text="Senso-ji Temple",
            source_id="s1111111111",
            status=EvidenceCoverageStatus.VERIFIED,
        ),
    ]
    validated = validate_evidence_refs(refs, source_map={src.id: src})
    assert len(validated) == 2
    assert validated[0].source_id is None
    assert validated[0].status == EvidenceCoverageStatus.UNVERIFIED
    assert validated[0].trust_level == EvidenceTrustLevel.UNVERIFIED
    assert validated[1].source_id == "s1111111111"
    assert validated[1].status == EvidenceCoverageStatus.VERIFIED


def test_strict_synthesis_schema_excludes_computed_evidence_fields() -> None:
    schema = prune_schema_node(ResearchDraft.model_json_schema(), root=True)
    serialized = str(schema)
    assert "evidence_refs" not in serialized
    assert "content_hash" not in serialized


def test_assemble_research_attaches_claim_evidence_and_preserves_across_recompute() -> None:
    sid_att = source_id_for_url("https://www.senso-ji.jp/")
    sid_hotel = source_id_for_url("https://www.booking.com/hotel/jp/asakusa-view.html")
    sid_rest = source_id_for_url("https://tabelog.com/tokyo/rest1/")

    sources = [
        ResearchSource(
            id=sid_att,
            title="Senso-ji Official Site",
            url="https://www.senso-ji.jp/",
            domain="senso-ji.jp",
            category=SourceCategory.OFFICIAL,
            confidence=0.92,
            verification=VerificationStatus.VERIFIED,
            retrieved_at=_ts(),
            section="attractions",
        ),
        ResearchSource(
            id=sid_hotel,
            title="Asakusa View Hotel on Booking.com",
            url="https://www.booking.com/hotel/jp/asakusa-view.html",
            domain="booking.com",
            category=SourceCategory.BOOKING,
            confidence=0.82,
            verification=VerificationStatus.VERIFIED,
            retrieved_at=_ts(),
            section="accommodation",
        ),
        ResearchSource(
            id=sid_rest,
            title="Kanda Matsuya Soba",
            url="https://tabelog.com/tokyo/rest1/",
            domain="tabelog.com",
            category=SourceCategory.REVIEW,
            confidence=0.75,
            verification=VerificationStatus.UNVERIFIED,
            retrieved_at=_ts(),
            section="restaurants",
        ),
    ]
    evidence_dicts = [
        {
            "url": "https://www.senso-ji.jp/",
            "title": "Senso-ji Official Site",
            "content": "Senso-ji Temple main hall is open daily 06:00-17:00 and admission is free.",
        },
        {
            "url": "https://www.booking.com/hotel/jp/asakusa-view.html",
            "title": "Asakusa View Hotel",
            "content": (
                "Asakusa View Hotel nightly rates start around JPY 18000 near Asakusa station."
            ),
        },
    ]

    draft = ResearchDraft(
        destination="Tokyo",
        overview="Vibrant metropolis blending temples and dining.",
        highlights=["Asakusa & Senso-ji"],
        attractions=[
            Attraction(
                name="Senso-ji Temple",
                category="Temple",
                description="Tokyo's oldest Buddhist temple.",
                location="Asakusa",
                opening_hours="06:00-17:00",
                price_note="Free admission",
                price_amount=0.0,
                price_currency="JPY",
                source_ids=[sid_att, "sdeadbeef00"],  # invalid id must be filtered
            ),
            Attraction(
                name="Unverified Hidden Shrine",
                category="Landmark",
                description="Quiet neighborhood shrine.",
                source_ids=[],
            ),
        ],
        restaurants=[
            RestaurantRecommendation(
                name="Kanda Matsuya",
                cuisine="Soba",
                description="Historic handmade soba noodle house.",
                area="Kanda",
                opening_hours="11:00-20:00",
                price_note="¥1500 per person",
                source_ids=[sid_rest],
            )
        ],
        transportation=Transportation(
            overview="Extensive rail and metro network.",
            routes=[
                TransportRouteOption(
                    mode="Flight",
                    departure_location="Delhi",
                    arrival_location="Tokyo",
                    price_amount=45000.0,
                    price_currency="INR",
                    price_scope=PriceScope.ROUND_TRIP,
                    source_ids=[],
                )
            ],
        ),
        accommodation=Accommodation(
            overview="Stay in Asakusa or Shinjuku.",
            areas=[
                AccommodationArea(name="Asakusa", description="Historic hub", source_ids=[sid_att])
            ],
            hotels=[
                HotelOption(
                    name="Asakusa View Hotel",
                    area="Asakusa",
                    price_per_night=18000.0,
                    currency="JPY",
                    price_scope=PriceScope.PER_ROOM_PER_NIGHT,
                    price_status=BookingPriceStatus.SOURCED_INDICATIVE,
                    listing_url="https://www.booking.com/hotel/jp/asakusa-view.html",
                    source_ids=[sid_hotel],
                )
            ],
        ),
        practical_info=PracticalInfo(
            visa="Visa required depending on passport.", source_ids=[sid_att]
        ),
        budget=BudgetDraft(
            currency="USD",
            breakdown=[
                BudgetBreakdownItem(
                    category="Food",
                    amount=50.0,
                    currency="USD",
                    scope=PriceScope.DAILY,
                    price_source="research_estimate",
                )
            ],
        ),
        source_usage=[
            SourceUsage(
                source_id=sid_att,
                category=SourceCategory.OFFICIAL,
                section="attractions",
            )
        ],
    )

    req = TripRequirements(
        destination="Tokyo",
        departure_location="Delhi",
        duration_days=4,
        travellers=2,
        budget=Budget(amount=1500, currency="USD"),
    )
    fx = FXRateTable(
        [
            FXRate(
                base_currency="JPY",
                quote_currency="USD",
                rate=Decimal("0.0067"),
                rate_date=date(2026, 6, 1),
                provider="frankfurter",
                retrieved_at=_ts(),
            ),
            FXRate(
                base_currency="INR",
                quote_currency="USD",
                rate=Decimal("0.012"),
                rate_date=date(2026, 6, 1),
                provider="frankfurter",
                retrieved_at=_ts(),
            ),
        ]
    )
    content = assemble_research(
        draft,
        sources,
        req,
        evidence=evidence_dicts,
        fx_rates=fx,
    )

    sensoji = next(a for a in content.attractions if a.name == "Senso-ji Temple")
    assert sensoji.source_ids == [sid_att]
    assert any(
        r.claim_type == EvidenceClaimType.OPENING_HOURS and r.source_id == sid_att
        for r in sensoji.evidence_refs
    )
    assert any(
        r.claim_type == EvidenceClaimType.FACT and r.excerpt and "06:00-17:00" in r.excerpt
        for r in sensoji.evidence_refs
    )

    # Unverified shrine must NOT silently inherit destination sources
    unverified_att = next(a for a in content.attractions if "Shrine" in a.name)
    assert unverified_att.source_ids == []
    assert all(
        r.source_id is None and r.status == EvidenceCoverageStatus.UNVERIFIED
        for r in unverified_att.evidence_refs
    )

    # Hotel gets accommodation + price + booking_provider claim refs
    hotel = content.accommodation.hotels[0]
    assert any(
        r.claim_type == EvidenceClaimType.BOOKING_PROVIDER and r.source_id == sid_hotel
        for r in hotel.evidence_refs
    )

    # FX-converted accommodation must retain hotel source_id and stay ESTIMATED.
    acc_budget = next(b for b in content.budget.breakdown if b.category == "Accommodation")
    assert acc_budget.source_ids == [sid_hotel]
    assert acc_budget.evidence_refs[0].status == EvidenceCoverageStatus.ESTIMATED
    assert acc_budget.evidence_refs[0].source_id == sid_hotel

    # Preserved across booking selection & pricing recompute
    selected = apply_booking_selection(content, req, hotel_id=hotel.id, fx_rates=fx)
    recomputed = recompute_pricing_only(selected, req, fx_rates=fx)
    acc_recomp = next(b for b in recomputed.budget.breakdown if b.category == "Accommodation")
    assert acc_recomp.source_ids == [sid_hotel]
    assert len(acc_recomp.evidence_refs) == 1

    # Source merge & remap keeps canonical IDs intact
    new_src = ResearchSource(
        id="temp-99",
        title="Booking Duplicate",
        url="https://www.booking.com/hotel/jp/asakusa-view.html",
        domain="booking.com",
        retrieved_at=_ts(),
    )
    merged_sources, id_map = merge_sources(recomputed.sources, [new_src])
    assert id_map["temp-99"] == sid_hotel
    remapped = remap_content_source_ids(recomputed, {"old-x": sid_hotel})
    assert len(merged_sources) == len(recomputed.sources)
    assert remapped.accommodation.hotels[0].evidence_refs


def test_sanitize_message_citations_strips_dangling_and_renumbers() -> None:
    s1 = EvidenceSource(
        id="s1111111111",
        title="JR East",
        url="https://www.jreast.co.jp/e/",
        domain="jreast.co.jp",
        source_type=EvidenceSourceType.OFFICIAL_PROVIDER,
        trust_level=EvidenceTrustLevel.HIGH,
        verification="verified",
        retrieved_at=_ts(),
    )
    s2 = EvidenceSource(
        id="s2222222222",
        title="Tokyo Metro",
        url="https://www.tokyometro.jp/en/",
        domain="tokyometro.jp",
        source_type=EvidenceSourceType.OFFICIAL_PROVIDER,
        trust_level=EvidenceTrustLevel.HIGH,
        verification="verified",
        retrieved_at=_ts(),
    )
    source_map, _, aliases = build_source_lookup([s1, s2])
    cleaned, refs, ordered_sources = sanitize_message_citations(
        "Use the Suica card [2] and visit Tsukiji [99] or Shibuya [sdeadbeef].",
        source_map=source_map,
        scoped_sources=[s1, s2],
        aliases=aliases,
    )
    assert cleaned == "Use the Suica card [1] and visit Tsukiji or Shibuya."
    assert len(ordered_sources) == 1
    assert ordered_sources[0].id == aliases["s2222222222"]
    assert ordered_sources[0].citation_number == 1
    assert refs[0].citation_number == 1
