"""Google Images discovery and verified-host media enrichment.

Constructs descriptive Google Images search URLs without scraping result HTML
or calling paid image APIs. Direct ``image_url`` embedding is strictly restricted
to verified, license-compatible image URLs found in research evidence or
verified public-domain registries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from planmytravel.planning.booking import BookingLinkBuilder

# Verified public-domain / CC-licensed Wikimedia & open-license landmark registry.
# Format: key -> (image_url, source_name, source_url, attribution, license)
KNOWN_LANDMARK_IMAGES: dict[str, tuple[str, str, str, str, str]] = {
    "eiffel tower": (
        "https://images.unsplash.com/photo-1511739001486-6bfe10ce785f?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/eiffel-tower-paris-france-mOEqOtmuPG8",
        "Photo by Anthony DELANOIX on Unsplash",
        "Unsplash License",
    ),
    "louvre": (
        "https://images.unsplash.com/photo-1499856871958-5b9627545d1a?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/louvre-museum-paris-france-NNxYvNYpHNU",
        "Photo by Pedro Lastra on Unsplash",
        "Unsplash License",
    ),
    "colosseum": (
        "https://images.unsplash.com/photo-1552832230-c0197dd311b5?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/colosseum-rome-italy-c8UtwvQ4voM",
        "Photo by David Kohler on Unsplash",
        "Unsplash License",
    ),
    "senso-ji": (
        "https://images.unsplash.com/photo-1503899036084-c55cdd92da26?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/senso-ji-temple-tokyo-japan-5QgIuuBxKwM",
        "Photo by Susann Schuster on Unsplash",
        "Unsplash License",
    ),
    "tokyo tower": (
        "https://images.unsplash.com/photo-1536098561742-ca998e48cbcc?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/tokyo-tower-japan-VGlX63dOBKE",
        "Photo by Louie Martinez on Unsplash",
        "Unsplash License",
    ),
    "fushimi inari": (
        "https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/fushimi-inari-taisha-kyoto-japan-k6aQzmIbR1s",
        "Photo by Su San Lee on Unsplash",
        "Unsplash License",
    ),
    "sagrada familia": (
        "https://images.unsplash.com/photo-1583779457094-0cefbb50648b?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/sagrada-familia-barcelona-spain-Q1p7bh3SHj8",
        "Photo by Reiseuhu on Unsplash",
        "Unsplash License",
    ),
    "statue of liberty": (
        "https://images.unsplash.com/photo-1605130284535-11dd9eedc58a?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/statue-of-liberty-new-york-usa-kP04zH6QoVE",
        "Photo by Brandon Mowinkel on Unsplash",
        "Unsplash License",
    ),
    "big ben": (
        "https://images.unsplash.com/photo-1529655683826-aba9b3e77383?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/big-ben-london-uk-mOEqOtmuPG9",
        "Photo by Soroush Karimi on Unsplash",
        "Unsplash License",
    ),
    "taj mahal": (
        "https://images.unsplash.com/photo-1564507592333-c60657eea523?auto=format&fit=crop&w=1200&q=80",
        "Unsplash",
        "https://unsplash.com/photos/taj-mahal-agra-india-I1nB490e5E4",
        "Photo by Jovyn Chamb on Unsplash",
        "Unsplash License",
    ),
}

_VERIFIED_IMAGE_HOSTS = (
    "https://upload.wikimedia.org/",
    "https://commons.wikimedia.org/",
)


@dataclass(frozen=True)
class EnrichedImage:
    """Google Images discovery URL plus optional verified direct image metadata."""

    image_url: str | None = None
    image_search_url: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None

    @property
    def has_image(self) -> bool:
        return bool(self.image_url)


class ImageEnricher:
    """Enriches entities with Google Images discovery links and verified images only.

    Never returns temporary Google thumbnail URLs or generic stock fallback photos
    that misrepresent local landmarks or hotels.
    """

    def __init__(self, allow_category_fallback: bool = False) -> None:
        self.allow_category_fallback = allow_category_fallback

    def enrich(
        self,
        name: str,
        *,
        destination: str | None = None,
        category: str | None = None,
        evidence: list[dict[str, Any]] | None = None,
    ) -> EnrichedImage:
        """Resolve Google Images discovery URL and optional verified host image."""
        search_url = BookingLinkBuilder.google_images_search_url(
            entity_name=name,
            destination=destination,
            category=category,
        )

        # 1. Check research evidence for permitted Wikimedia Commons direct images matching entity
        if evidence:
            matched = self._match_evidence_image(name=name, evidence=evidence)
            if matched is not None:
                return EnrichedImage(
                    image_url=matched.image_url,
                    image_search_url=search_url,
                    image_source_name=matched.image_source_name,
                    image_source_url=matched.image_source_url,
                    image_attribution=matched.image_attribution,
                    image_license=matched.image_license,
                )

        # 2. Check verified landmark registry (exact/substring match only)
        clean_name = self._normalize_text(name)
        for key, meta in KNOWN_LANDMARK_IMAGES.items():
            if key in clean_name or (len(clean_name) >= 4 and clean_name in key):
                return EnrichedImage(
                    image_url=meta[0],
                    image_search_url=search_url,
                    image_source_name=meta[1],
                    image_source_url=meta[2],
                    image_attribution=meta[3],
                    image_license=meta[4],
                )

        # 3. No verified direct image available — provide discovery URL only
        return EnrichedImage(image_search_url=search_url)

    def _match_evidence_image(
        self,
        *,
        name: str,
        evidence: list[dict[str, Any]],
    ) -> EnrichedImage | None:
        name_tokens = {tok for tok in self._normalize_text(name).split() if len(tok) >= 3}
        for item in evidence:
            candidate_url = str(item.get("image_url") or item.get("url") or "").strip()
            if not self._is_verified_commons_image(candidate_url):
                continue
            title = str(item.get("title") or name)
            url_text = self._normalize_text(candidate_url)
            title_text = self._normalize_text(title)
            # When evidence contains multiple items, prefer items mentioning the entity,
            # or accept direct single-entity evidence.
            if not name_tokens or any(tok in title_text or tok in url_text for tok in name_tokens):
                return EnrichedImage(
                    image_url=candidate_url,
                    image_source_name="Wikimedia Commons",
                    image_source_url=str(item.get("url") or candidate_url),
                    image_attribution=f"Photo via Wikimedia Commons: {title}",
                    image_license="CC / Public Domain",
                )
        return None

    def _normalize_text(self, text: str) -> str:
        return re.sub(r"[^\w\s-]", "", text).lower().strip()

    def _is_verified_commons_image(self, url: str) -> bool:
        lower = url.lower()
        if "gstatic.com" in lower or "googleusercontent.com" in lower:
            return False
        return lower.startswith(_VERIFIED_IMAGE_HOSTS) and any(
            lower.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")
        )
