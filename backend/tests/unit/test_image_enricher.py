from planmytravel.planning.images import ImageEnricher


def test_image_enricher_known_landmark_and_google_search_url() -> None:
    enricher = ImageEnricher()
    result = enricher.enrich("Eiffel Tower visit", destination="Paris")

    assert result.has_image is True
    assert result.image_url is not None
    assert result.image_source_name == "Unsplash"
    assert result.image_license == "Unsplash License"
    assert result.image_search_url is not None
    assert result.image_search_url.startswith("https://www.google.com/search?tbm=isch&q=")
    assert "Eiffel+Tower" in result.image_search_url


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
    assert result.image_search_url is not None


def test_image_enricher_no_fake_category_fallback() -> None:
    enricher = ImageEnricher()
    result = enricher.enrich("Robbers Cave", destination="Dehradun", category="Nature")

    # Never invents unrelated stock images; only builds Google Images discovery URL
    assert result.has_image is False
    assert result.image_url is None
    assert (
        result.image_search_url
        == "https://www.google.com/search?tbm=isch&q=Robbers+Cave+Dehradun+Nature"
    )


def test_image_enricher_rejects_temporary_google_thumbnails() -> None:
    enricher = ImageEnricher()
    evidence = [
        {
            "title": "Robbers Cave",
            "url": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTest.jpg",
        }
    ]
    result = enricher.enrich("Robbers Cave", destination="Dehradun", evidence=evidence)

    assert result.has_image is False
    assert result.image_url is None
    assert result.image_search_url is not None
