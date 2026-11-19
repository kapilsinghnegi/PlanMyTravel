from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from planmytravel.ai.research.evidence import (
    classify_evidence,
    classify_source,
    confidence_for,
    dedupe_evidence,
    evidence_identity,
    is_fresh,
    verification_for,
)
from planmytravel.db.base import utcnow
from planmytravel.schemas.research import SourceCategory, VerificationStatus


def test_classify_source_prioritises_official_and_safety_domains() -> None:
    assert classify_source(url="https://www.gov.uk/foreign-travel-advice/japan") == (
        SourceCategory.SAFETY
    )
    assert classify_source(url="https://travel.state.gov/content/japan.html") == (
        SourceCategory.SAFETY
    )
    assert classify_source(url="https://www.visitjapan.jp/en/") == SourceCategory.TOURISM
    assert classify_source(url="https://www.mofa.go.jp/visa/") == SourceCategory.OFFICIAL


def test_classify_source_recognises_travel_service_hosts() -> None:
    assert classify_source(url="https://www.booking.com/hotels/japan.html") == (
        SourceCategory.ACCOMMODATION
    )
    assert classify_source(url="https://www.rome2rio.com/s/Tokyo/Kyoto") == (
        SourceCategory.TRANSPORT
    )
    assert classify_source(url="https://www.lonelyplanet.com/japan") == SourceCategory.GUIDE
    assert classify_source(url="https://guide.michelin.com/jp/en/tokyo") == SourceCategory.FOOD
    assert classify_source(url="https://example.com/blog") == SourceCategory.OTHER


def test_confidence_blends_provider_score_and_content_quality() -> None:
    strong = confidence_for(category=SourceCategory.OFFICIAL, score=0.9, content="x" * 120)
    weak = confidence_for(category=SourceCategory.OTHER, score=0.1, content=None)

    assert strong > weak
    assert 0.0 <= weak <= 1.0
    assert 0.0 <= strong <= 1.0


def test_verification_distinguishes_verified_estimated_and_unverified() -> None:
    assert verification_for(SourceCategory.OFFICIAL, 0.9) == VerificationStatus.VERIFIED
    assert verification_for(SourceCategory.GUIDE, 0.7) == VerificationStatus.ESTIMATED
    assert verification_for(SourceCategory.OTHER, 0.3) == VerificationStatus.UNVERIFIED
    # An official source with a very low confidence is not automatically verified.
    assert verification_for(SourceCategory.OFFICIAL, 0.4) == VerificationStatus.UNVERIFIED


def test_freshness_uses_retrieval_age() -> None:
    now = utcnow()
    assert is_fresh(now - timedelta(days=2), max_age_days=30, now=now)
    assert not is_fresh(now - timedelta(days=40), max_age_days=30, now=now)


@dataclass
class Item:
    url: str
    title: str


def test_dedupe_evidence_removes_url_and_title_duplicates() -> None:
    items = [
        Item(url="https://example.com/a", title="Japan Guide"),
        Item(url="https://example.com/a", title="Different title"),
        Item(url="https://example.com/b", title="Japan Guide!"),
        Item(url="https://example.com/c", title="Kyoto Guide"),
    ]

    kept = dedupe_evidence(items)

    assert [item.url for item in kept] == [
        "https://example.com/a",
        "https://example.com/c",
    ]
    assert evidence_identity(url="https://example.com/b", title="Japan Guide!") == (
        "example.com",
        "japanguide",
    )


def test_classify_evidence_returns_a_single_metadata_record() -> None:
    metadata = classify_evidence(
        url="https://www.visitjapan.jp/en/",
        title="Japan Travel",
        content="Official tourism information " * 10,
        score=0.9,
        retrieved_at=utcnow(),
        max_age_days=30,
    )

    assert metadata.category == SourceCategory.TOURISM
    assert metadata.verification == VerificationStatus.VERIFIED
    assert metadata.fresh is True
