from datetime import UTC, datetime

import httpx
import pytest

from planmytravel.ai.research.visual import enrich_research_images
from planmytravel.planning.image_validation import (
    _VALIDATION_CACHE,
    resolve_public_host,
    validate_remote_image_url,
    verify_remote_image,
)
from planmytravel.planning.images import _DISCOVERY_CACHE
from planmytravel.planning.interfaces import PlannedDay, ScheduledActivity
from planmytravel.planning.scheduler import _deduplicate_activity_images
from planmytravel.schemas.research import (
    Accommodation,
    Attraction,
    BudgetEstimate,
    HotelOption,
    PracticalInfo,
    ResearchContent,
    SynthesisStatus,
    Transportation,
)


def test_validate_remote_image_url_blocks_ssrf_and_unsafe_schemes() -> None:
    assert (
        validate_remote_image_url("https://upload.wikimedia.org/wikipedia/commons/a/a1/Pic.jpg")
        == "https://upload.wikimedia.org/wikipedia/commons/a/a1/Pic.jpg"
    )
    assert validate_remote_image_url("http://upload.wikimedia.org/pic.jpg") is None
    assert validate_remote_image_url("javascript:alert(1)") is None
    assert validate_remote_image_url("data:image/png;base64,AAAA") is None
    assert validate_remote_image_url("https://localhost/secret.jpg") is None
    assert validate_remote_image_url("https://127.0.0.1/secret.jpg") is None
    assert validate_remote_image_url("https://169.254.169.254/latest/meta-data") is None
    assert validate_remote_image_url("https://10.0.0.5/internal.jpg") is None
    assert validate_remote_image_url("https://encrypted-tbn0.gstatic.com/images?q=tbn:123") is None
    assert validate_remote_image_url("https://images.unsplash.com/photo-123") is None


def test_resolve_public_host_blocks_private_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "planmytravel.planning.image_validation.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(2, 1, 6, "", ("127.0.0.1", 0))],
    )
    assert resolve_public_host("evil.rebind.test") is False


@pytest.mark.asyncio
async def test_verify_remote_image_blocks_ssrf_redirect() -> None:
    _VALIDATION_CACHE.clear()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "http://127.0.0.1:8000/internal.png"},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        outcome = await verify_remote_image(
            "https://example.com/photo.jpg",
            client=client,
            check_dns=False,
            use_cache=False,
        )

    assert outcome.is_valid is False
    assert outcome.image_status == "unavailable"


@pytest.mark.asyncio
async def test_verify_remote_image_enforces_mime_size_and_caches() -> None:
    _VALIDATION_CACHE.clear()
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if "html.jpg" in str(request.url):
            return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html/>")
        if "missing.jpg" in str(request.url):
            return httpx.Response(404)
        if "huge.jpg" in str(request.url):
            return httpx.Response(
                200,
                headers={"content-type": "image/jpeg", "content-length": str(9_000_000)},
            )
        return httpx.Response(
            200,
            headers={"content-type": "image/jpeg", "content-length": "42000"},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        bad_mime = await verify_remote_image(
            "https://example.org/html.jpg", client=client, check_dns=False, use_cache=False
        )
        missing = await verify_remote_image(
            "https://example.org/missing.jpg", client=client, check_dns=False, use_cache=False
        )
        huge = await verify_remote_image(
            "https://example.org/huge.jpg", client=client, check_dns=False, use_cache=False
        )
        valid_1 = await verify_remote_image(
            "https://example.org/ok.jpg", client=client, check_dns=False, use_cache=True
        )
        valid_2 = await verify_remote_image(
            "https://example.org/ok.jpg", client=client, check_dns=False, use_cache=True
        )

    assert bad_mime.is_valid is False
    assert missing.is_valid is False
    assert missing.image_status == "expired"
    assert huge.is_valid is False
    assert valid_1.is_valid is True
    assert valid_1.image_status == "verified"
    assert valid_2.is_valid is True
    assert calls == 4  # ok.jpg hit cache on 2nd call


@pytest.mark.asyncio
async def test_enrich_research_images_non_blocking_on_failure_and_deduplicates() -> None:
    _DISCOVERY_CACHE.clear()
    _VALIDATION_CACHE.clear()

    now = datetime.now(UTC)
    content = ResearchContent(
        destination="Jaipur",
        overview="Historic Pink City.",
        highlights=[],
        insights=[],
        attractions=[
            Attraction(
                id="attr-1",
                name="Amber Fort",
                category="Fort",
                description="Hilltop fort",
                source_ids=[],
            ),
            Attraction(
                id="attr-2",
                name="Amber Fort Twin",
                category="Fort",
                description="Another fort view",
                source_ids=[],
            ),
        ],
        local_experiences=[],
        restaurants=[],
        day_trips=[],
        accommodation=Accommodation(
            overview="Hotels near old city.",
            hotels=[
                HotelOption(
                    id="h1",
                    name="Unmatched Property XYZ",
                    accommodation_type="hotel",
                )
            ],
        ),
        transportation=Transportation(overview="Road and rail options."),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(),
        sources=[],
        synthesis_status=SynthesisStatus.COMPLETE,
        last_researched_at=now,
    )

    shared_photo = "https://upload.wikimedia.org/wikipedia/commons/5/55/Amber_Fort.jpg"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"content-type": "image/jpeg", "content-length": "5000"}
            )
        gsr = request.url.params.get("gsrsearch", "")
        if "Unmatched" in gsr:
            raise httpx.ConnectTimeout("simulated timeout")
        if "Amber Fort" in gsr:
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "1": {
                                "title": "File:Amber Fort.jpg",
                                "imageinfo": [
                                    {
                                        "mime": "image/jpeg",
                                        "width": 1000,
                                        "height": 700,
                                        "thumburl": shared_photo,
                                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Amber_Fort.jpg",
                                        "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}},
                                    }
                                ],
                            }
                        }
                    }
                },
            )
        return httpx.Response(503)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        # Mock resolve_public_host so offline unit test does not touch DNS
        import planmytravel.planning.image_validation as iv_mod

        orig_dns = iv_mod.resolve_public_host
        iv_mod.resolve_public_host = lambda _host: True
        try:
            enriched = await enrich_research_images(content, client=client)
        finally:
            iv_mod.resolve_public_host = orig_dns

    # Research succeeded despite hotel timeout & 503 for destination
    assert enriched.attractions[0].image is not None
    assert enriched.attractions[0].image.image_url == shared_photo
    # Duplicate image URL is NOT assigned to second attraction
    assert enriched.attractions[1].image is None or enriched.attractions[1].image.image_url is None
    assert enriched.accommodation.hotels[0].image is None


def test_deduplicate_activity_images_prevents_repetition() -> None:
    same_url = "https://upload.wikimedia.org/wikipedia/commons/a/a1/Lake.jpg"
    day1 = PlannedDay(
        day_number=1,
        date=None,
        title="Day 1",
        description=None,
        notes=None,
        activities=[
            ScheduledActivity(
                order_index=0,
                title="Lake View",
                metadata={
                    "image_url": same_url,
                    "image_search_url": "https://www.google.com/search?tbm=isch&q=Lake",
                    "image_license": "CC BY 4.0",
                },
            ),
            ScheduledActivity(
                order_index=1,
                title="Lake Boat",
                metadata={
                    "image_url": same_url,
                    "image_search_url": "https://www.google.com/search?tbm=isch&q=Boat",
                    "image_license": "CC BY 4.0",
                },
            ),
        ],
    )
    cleaned = _deduplicate_activity_images([day1])
    assert cleaned[0].activities[0].metadata["image_url"] == same_url
    assert "image_url" not in cleaned[0].activities[1].metadata
    assert (
        cleaned[0].activities[1].metadata["image_search_url"]
        == "https://www.google.com/search?tbm=isch&q=Boat"
    )


@pytest.mark.asyncio
async def test_long_wikimedia_artist_and_timeout_partial_success() -> None:
    import asyncio

    from planmytravel.planning.images import gather_bounded

    _DISCOVERY_CACHE.clear()
    _VALIDATION_CACHE.clear()

    long_artist = "Photographer " + ("A" * 340)
    now = datetime.now(UTC)
    content = ResearchContent(
        destination="Karnataka",
        overview="Coastal and heritage state.",
        attractions=[
            Attraction(
                id="a1",
                name="Mysore Palace",
                category="historical",
                description="Royal palace.",
                source_ids=[],
            )
        ],
        local_experiences=[],
        restaurants=[],
        day_trips=[],
        accommodation=Accommodation(overview="Hotels", hotels=[]),
        transportation=Transportation(overview="Flights"),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(),
        sources=[],
        synthesis_status=SynthesisStatus.COMPLETE,
        last_researched_at=now,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"content-type": "image/jpeg", "content-length": "4200"}
            )
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:India_Karnataka_location_map.png",
                            "imageinfo": [
                                {
                                    "mime": "image/png",
                                    "width": 1000,
                                    "height": 800,
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/3/31/Map.png",
                                    "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}},
                                }
                            ],
                        },
                        "2": {
                            "title": "File:Mysore_Palace_Karnataka.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 800,
                                    "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f3/Mysore.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Mysore.jpg",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                        "Artist": {"value": long_artist},
                                    },
                                }
                            ],
                        },
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        import planmytravel.planning.image_validation as iv_mod

        orig_dns = iv_mod.resolve_public_host
        iv_mod.resolve_public_host = lambda _host: True
        try:
            enriched = await enrich_research_images(content, client=client)
        finally:
            iv_mod.resolve_public_host = orig_dns

    # Long artist bio was safely bounded (<= 300) and location_map PNG was skipped
    assert enriched.destination_image is not None
    assert (
        enriched.destination_image.image_url
        == "https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f3/Mysore.jpg"
    )
    assert len(enriched.destination_image.attribution or "") <= 300

    async def fast() -> str:
        return "ok"

    async def slow() -> str:
        await asyncio.sleep(1.0)
        return "late"

    partial = await gather_bounded([fast(), slow()], concurrency=2, timeout_seconds=0.05)
    assert partial[0] == "ok"
    assert isinstance(partial[1], TimeoutError)
