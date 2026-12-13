"""Shared image schema adapters and non-blocking visual discovery for research."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.image_validation import validate_remote_image_url
from planmytravel.planning.images import EnrichedImage, ImageEnricher, gather_bounded
from planmytravel.schemas.research import (
    ImageCandidateSchema,
    ImageMetadataSchema,
    ResearchContent,
    SynthesisStatus,
)

logger = logging.getLogger(__name__)


def _clip(value: str | None, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned[:max_len] if cleaned else None


def image_metadata_from_enriched(
    img: EnrichedImage,
    *,
    fallback_search_url: str | None = None,
) -> ImageMetadataSchema:
    """Convert an ``EnrichedImage`` domain object into an API ``ImageMetadataSchema``."""
    return ImageMetadataSchema(
        id=_clip(img.id, 80),
        entity_type=_clip(img.entity_type, 40),
        entity_id=_clip(img.entity_id, 120),
        image_url=_clip(img.image_url, 2000),
        image_search_url=_clip(img.image_search_url or fallback_search_url, 2000),
        source_name=_clip(img.image_source_name, 120),
        source_url=_clip(img.image_source_url, 2000),
        source_domain=_clip(img.source_domain, 120),
        alt_text=_clip(img.alt_text, 300),
        attribution=_clip(img.image_attribution, 300),
        license=_clip(img.image_license, 120),
        license_url=_clip(img.license_url, 2000),
        reuse_status=_clip(img.reuse_status, 40) or "discovery_only",
        width=img.width if img.width and img.width >= 1 else None,
        height=img.height if img.height and img.height >= 1 else None,
        discovered_at=img.discovered_at,
        validated_at=img.validated_at,
        image_status=_clip(img.image_status, 40) or "discovery_only",
        is_primary=img.is_primary,
        candidates=[
            ImageCandidateSchema(
                id=_clip(cand.id, 80) or "img-candidate",
                entity_type=_clip(cand.entity_type, 40),
                entity_id=_clip(cand.entity_id, 120),
                image_url=_clip(cand.image_url, 2000),
                image_search_url=_clip(cand.image_search_url, 2000),
                source_name=_clip(cand.source_name, 120),
                source_url=_clip(cand.source_url, 2000),
                source_domain=_clip(cand.source_domain, 120),
                alt_text=_clip(cand.alt_text, 300),
                attribution=_clip(cand.attribution, 300),
                license=_clip(cand.license, 120),
                license_url=_clip(cand.license_url, 2000),
                reuse_status=_clip(cand.reuse_status, 40) or "discovery_only",
                width=cand.width if cand.width and cand.width >= 1 else None,
                height=cand.height if cand.height and cand.height >= 1 else None,
                discovered_at=cand.discovered_at,
                validated_at=cand.validated_at,
                image_status=_clip(cand.image_status, 40) or "discovery_only",
                is_primary=cand.is_primary,
            )
            for cand in img.candidates[:5]
        ],
    )


def _has_valid_existing_image(meta: ImageMetadataSchema | None) -> bool:
    return bool(
        meta is not None
        and meta.image_url
        and validate_remote_image_url(meta.image_url) is not None
    )


async def enrich_research_images(
    content: ResearchContent,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 15.0,
) -> ResearchContent:
    """Best-effort async open-license visual discovery on assembled research.

    Strictly optional and non-blocking: exceptions or timeouts leave ``content``
    unchanged with Google Images discovery URLs intact. Preserves valid existing
    image URLs without overwriting them and prevents duplicate ``image_url``
    assignments across entities in the same research result.
    """
    if content.synthesis_status != SynthesisStatus.COMPLETE:
        return content

    destination = content.destination or ""
    if not destination.strip():
        return content

    enricher = ImageEnricher(allow_category_fallback=False)
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=4.5)

    # Seed used_urls with all already-valid existing entity image URLs so retries
    # never overwrite working photos or produce duplicates across entities.
    used_urls: set[str] = set()
    for existing_meta in (
        content.destination_image,
        *[a.image for a in content.attractions],
        *[e.image for e in content.local_experiences],
        *[r.image for r in content.restaurants],
        *[d.image for d in content.day_trips],
        *[h.image for h in content.accommodation.hotels],
    ):
        if _has_valid_existing_image(existing_meta) and existing_meta and existing_meta.image_url:
            used_urls.add(existing_meta.image_url)

    try:
        tasks: list[tuple[str, int, Any]] = []

        if not _has_valid_existing_image(content.destination_image):
            tasks.append(
                (
                    "destination",
                    0,
                    enricher.discover_and_enrich(
                        destination,
                        destination=destination,
                        category="destination",
                        entity_type="destination",
                        entity_id="destination",
                        client=http,
                    ),
                )
            )

        for idx, att in enumerate(content.attractions[:10]):
            if not _has_valid_existing_image(att.image):
                tasks.append(
                    (
                        "attraction",
                        idx,
                        enricher.discover_and_enrich(
                            att.name,
                            destination=att.location or destination,
                            category=att.category,
                            entity_type="attraction",
                            entity_id=att.id,
                            client=http,
                        ),
                    )
                )

        for idx, exp in enumerate(content.local_experiences[:4]):
            if not _has_valid_existing_image(exp.image):
                tasks.append(
                    (
                        "experience",
                        idx,
                        enricher.discover_and_enrich(
                            exp.name,
                            destination=exp.location or destination,
                            category=exp.category,
                            entity_type="experience",
                            entity_id=exp.id,
                            client=http,
                        ),
                    )
                )

        for idx, rest in enumerate(content.restaurants[:4]):
            if not _has_valid_existing_image(rest.image):
                tasks.append(
                    (
                        "restaurant",
                        idx,
                        enricher.discover_and_enrich(
                            rest.name,
                            destination=rest.area or destination,
                            category="restaurant",
                            entity_type="restaurant",
                            entity_id=rest.id,
                            client=http,
                        ),
                    )
                )

        for idx, trip in enumerate(content.day_trips[:4]):
            if not _has_valid_existing_image(trip.image):
                tasks.append(
                    (
                        "day_trip",
                        idx,
                        enricher.discover_and_enrich(
                            trip.name,
                            destination=trip.region or destination,
                            category="day trip",
                            entity_type="day_trip",
                            entity_id=trip.id,
                            client=http,
                        ),
                    )
                )

        for idx, hotel in enumerate(content.accommodation.hotels[:6]):
            if not _has_valid_existing_image(hotel.image):
                tasks.append(
                    (
                        "hotel",
                        idx,
                        enricher.discover_and_enrich(
                            hotel.name,
                            destination=hotel.area or destination,
                            category=hotel.accommodation_type,
                            entity_type="hotel",
                            entity_id=hotel.id,
                            client=http,
                        ),
                    )
                )

        if not tasks:
            return content

        started_at = time.monotonic()
        priority_entries: list[tuple[int, tuple[str, int, Any]]] = []
        secondary_entries: list[tuple[int, tuple[str, int, Any]]] = []
        for pos, entry in enumerate(tasks):
            kind, idx, _ = entry
            is_priority = (
                kind == "destination"
                or (kind == "attraction" and idx < 6)
                or (kind == "hotel" and idx < 4)
            )
            if is_priority:
                priority_entries.append((pos, entry))
            else:
                secondary_entries.append((pos, entry))

        results: list[Any] = [None] * len(tasks)
        if priority_entries:
            wave1_budget = (
                timeout_seconds
                if not secondary_entries
                else max(timeout_seconds * 0.65, min(timeout_seconds, 0.05))
            )
            wave1_outcomes = await gather_bounded(
                [entry[2] for _, entry in priority_entries],
                concurrency=6,
                timeout_seconds=wave1_budget,
            )
            for (pos, _), outcome in zip(priority_entries, wave1_outcomes, strict=False):
                results[pos] = outcome

        if secondary_entries:
            elapsed = time.monotonic() - started_at
            remaining = timeout_seconds - elapsed
            if remaining > 0.02:
                wave2_outcomes = await gather_bounded(
                    [entry[2] for _, entry in secondary_entries],
                    concurrency=6,
                    timeout_seconds=remaining,
                )
                for (pos, _), outcome in zip(secondary_entries, wave2_outcomes, strict=False):
                    results[pos] = outcome
            else:
                for _, entry in secondary_entries:
                    entry[2].close()

        def _pick_unique_schema(
            img: EnrichedImage, fallback_name: str
        ) -> ImageMetadataSchema | None:
            if not img.image_url:
                return None
            if img.image_url not in used_urls:
                used_urls.add(img.image_url)
                return image_metadata_from_enriched(
                    img,
                    fallback_search_url=BookingLinkBuilder.google_images_search_url(
                        fallback_name, destination=destination
                    ),
                )
            for cand in img.candidates[1:]:
                if cand.image_url and cand.image_url not in used_urls:
                    used_urls.add(cand.image_url)
                    alt_img = EnrichedImage(
                        id=cand.id,
                        entity_type=cand.entity_type,
                        entity_id=cand.entity_id,
                        image_url=cand.image_url,
                        image_search_url=cand.image_search_url,
                        image_source_name=cand.source_name,
                        image_source_url=cand.source_url,
                        source_domain=cand.source_domain,
                        alt_text=cand.alt_text,
                        image_attribution=cand.attribution,
                        image_license=cand.license,
                        license_url=cand.license_url,
                        reuse_status=cand.reuse_status,
                        width=cand.width,
                        height=cand.height,
                        discovered_at=cand.discovered_at,
                        validated_at=cand.validated_at,
                        image_status=cand.image_status,
                        is_primary=True,
                        candidates=img.candidates,
                    )
                    return image_metadata_from_enriched(
                        alt_img,
                        fallback_search_url=BookingLinkBuilder.google_images_search_url(
                            fallback_name, destination=destination
                        ),
                    )
            return None

        dest_image = content.destination_image
        attractions = list(content.attractions)
        experiences = list(content.local_experiences)
        restaurants = list(content.restaurants)
        day_trips = list(content.day_trips)
        hotels = list(content.accommodation.hotels)

        for (kind, idx, _), outcome in zip(tasks, results, strict=False):
            if isinstance(outcome, BaseException) or not isinstance(outcome, EnrichedImage):
                continue
            try:
                if kind == "destination":
                    schema = _pick_unique_schema(outcome, destination)
                    if schema is not None:
                        dest_image = schema
                elif kind == "attraction":
                    schema = _pick_unique_schema(outcome, attractions[idx].name)
                    if schema is not None:
                        attractions[idx] = attractions[idx].model_copy(update={"image": schema})
                elif kind == "experience":
                    schema = _pick_unique_schema(outcome, experiences[idx].name)
                    if schema is not None:
                        experiences[idx] = experiences[idx].model_copy(update={"image": schema})
                elif kind == "restaurant":
                    schema = _pick_unique_schema(outcome, restaurants[idx].name)
                    if schema is not None:
                        restaurants[idx] = restaurants[idx].model_copy(update={"image": schema})
                elif kind == "day_trip":
                    schema = _pick_unique_schema(outcome, day_trips[idx].name)
                    if schema is not None:
                        day_trips[idx] = day_trips[idx].model_copy(update={"image": schema})
                elif kind == "hotel":
                    schema = _pick_unique_schema(outcome, hotels[idx].name)
                    if schema is not None:
                        hotels[idx] = hotels[idx].model_copy(update={"image": schema})
            except Exception as exc:
                logger.debug("Skipping image metadata for %s[%s]: %s", kind, idx, exc)

        updated_acc = content.accommodation.model_copy(update={"hotels": hotels})
        return content.model_copy(
            update={
                "destination_image": dest_image,
                "attractions": attractions,
                "local_experiences": experiences,
                "restaurants": restaurants,
                "day_trips": day_trips,
                "accommodation": updated_acc,
            }
        )
    except Exception as exc:
        logger.debug("Optional visual research enrichment skipped: %s", exc)
        return content
    finally:
        if owns_client:
            await http.aclose()


__all__ = ["enrich_research_images", "image_metadata_from_enriched"]
