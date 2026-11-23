import httpx
import pytest

from planmytravel.planning.images import (
    _DISCOVERY_CACHE,
    ImageEnricher,
    WikimediaImageDiscovery,
    is_reusable_license,
)


def test_image_enricher_google_search_url_no_stock_defaults() -> None:
    enricher = ImageEnricher()
    result = enricher.enrich("Eiffel Tower", destination="Paris")

    # Never uses Unsplash/Pexels defaults synchronously; always provides Google Images URL
    assert result.has_image is False
    assert result.image_url is None
    assert result.reuse_status == "discovery_only"
    assert result.image_source_name is None
    assert result.image_search_url is not None
    assert result.image_search_url.startswith("https://www.google.com/search?tbm=isch&q=")
    assert "Eiffel+Tower" in result.image_search_url
    assert "Paris" in result.image_search_url


def test_image_enricher_wikimedia_commons_evidence() -> None:
    enricher = ImageEnricher(allow_category_fallback=False)
    evidence = [
        {"title": "Travel Blog", "url": "https://example.com/guide"},
        {
            "title": "Historical Gate",
            "url": "https://upload.wikimedia.org/wikipedia/commons/a/a1/Gate.jpg",
        },
    ]
    result = enricher.enrich("Unknown Ancient Gate", destination="Jaipur", evidence=evidence)

    assert result.has_image is True
    assert result.image_url == "https://upload.wikimedia.org/wikipedia/commons/a/a1/Gate.jpg"
    assert result.image_source_name == "Wikimedia Commons"
    assert result.image_license == "CC / Public Domain"
    assert result.reuse_status == "licensed_reusable"
    assert result.image_search_url is not None


def test_image_enricher_no_fake_category_fallback() -> None:
    enricher = ImageEnricher()
    result = enricher.enrich("Robbers Cave", destination="Dehradun", category="Nature")

    assert result.has_image is False
    assert result.image_url is None
    assert (
        result.image_search_url
        == "https://www.google.com/search?tbm=isch&q=Robbers+Cave+Dehradun+Nature"
    )


def test_image_enricher_rejects_temporary_google_thumbnails_and_copyrighted() -> None:
    enricher = ImageEnricher()
    evidence = [
        {
            "title": "Robbers Cave",
            "url": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTest.jpg",
        },
        {
            "title": "Robbers Cave",
            "url": "https://upload.wikimedia.org/wikipedia/commons/a/a1/Cave.jpg",
            "license": "Copyrighted — All rights reserved",
        },
    ]
    result = enricher.enrich("Robbers Cave", destination="Dehradun", evidence=evidence)

    assert result.has_image is False
    assert result.image_url is None
    assert result.image_search_url is not None


def test_reusable_license_allowlist_and_blocklist() -> None:
    assert is_reusable_license("CC BY-SA 4.0") is True
    assert is_reusable_license("CC0") is True
    assert is_reusable_license("Public domain") is True
    assert is_reusable_license("CC BY-NC 4.0") is False
    assert is_reusable_license("Copyrighted") is False
    assert is_reusable_license("Unknown") is False
    assert is_reusable_license(None) is False


@pytest.mark.asyncio
async def test_wikimedia_discovery_filters_by_license_and_caches() -> None:
    _DISCOVERY_CACHE.clear()
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Hawa Mahal Copyrighted.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 800,
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/1/11/Locked.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Locked.jpg",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "Copyrighted"},
                                        "Artist": {"value": "Commercial Studio"},
                                    },
                                }
                            ],
                        },
                        "2": {
                            "title": "File:Hawa Mahal Jaipur 2023.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1280,
                                    "height": 853,
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/2/22/Hawa_Mahal.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Hawa_Mahal.jpg",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                        "LicenseUrl": {
                                            "value": "https://creativecommons.org/licenses/by-sa/4.0"
                                        },
                                        "Artist": {
                                            "value": "<a href='https://commons.wikimedia.org'>Traveler</a>"
                                        },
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
        cands_first = await WikimediaImageDiscovery.search(
            name="Hawa Mahal",
            destination="Jaipur",
            entity_type="attraction",
            search_url="https://www.google.com/search?tbm=isch&q=Hawa+Mahal+Jaipur",
            client=client,
        )
        cands_second = await WikimediaImageDiscovery.search(
            name="Hawa Mahal",
            destination="Jaipur",
            entity_type="attraction",
            search_url="https://www.google.com/search?tbm=isch&q=Hawa+Mahal+Jaipur",
            client=client,
        )

    assert len(cands_first) == 1
    assert (
        cands_first[0].image_url
        == "https://upload.wikimedia.org/wikipedia/commons/2/22/Hawa_Mahal.jpg"
    )
    assert cands_first[0].license == "CC BY-SA 4.0"
    assert cands_first[0].attribution == "Traveler (via Wikimedia Commons)"
    assert cands_first[0].reuse_status == "licensed_reusable"
    assert cands_second == cands_first
    assert calls == 1  # Served second call from discovery cache


@pytest.mark.asyncio
async def test_wikimedia_hotel_strict_match_prevents_mismatch() -> None:
    _DISCOVERY_CACHE.clear()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Generic Jaipur Street View.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1000,
                                    "height": 700,
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/3/33/Street.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Street.jpg",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY 4.0"},
                                        "ImageDescription": {"value": "Unrelated street photo"},
                                    },
                                }
                            ],
                        }
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        cands = await WikimediaImageDiscovery.search(
            name="Rambagh Palace Hotel",
            destination="Jaipur",
            entity_type="hotel",
            search_url="https://www.google.com/search?tbm=isch&q=Rambagh+Palace+Jaipur",
            strict_entity_match=True,
            client=client,
        )

    assert cands == []


@pytest.mark.asyncio
async def test_wikimedia_falls_back_to_clean_name_when_region_too_broad() -> None:
    _DISCOVERY_CACHE.clear()
    seen_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("gsrsearch", "")
        seen_queries.append(q)
        if "South India" in q:
            return httpx.Response(200, json={"query": {"pages": {}}})
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Kapaleeshwarar_Temple_Chennai.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 800,
                                    "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/12/Kapal.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Kapal.jpg",
                                    "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}},
                                }
                            ],
                        }
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        cands = await WikimediaImageDiscovery.search(
            name="Kapaleeshwarar Temple",
            destination="South India",
            entity_type="attraction",
            search_url="https://www.google.com/search?tbm=isch&q=Kapaleeshwarar+Temple",
            client=client,
        )

    assert len(cands) == 1
    assert (
        cands[0].image_url == "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/12/Kapal.jpg"
    )
    assert seen_queries == ["Kapaleeshwarar Temple South India", "Kapaleeshwarar Temple"]
