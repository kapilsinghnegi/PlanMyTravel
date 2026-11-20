"""External booking, comparison, and map discovery link builders.

PlanMyTravel does not perform in-app bookings. This module constructs validated
outbound search and comparison links for hotels, flights/trains, experiences,
restaurants, and maps so travelers can inspect live prices and book directly
on external provider platforms.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, quote_plus, urlencode

EXTERNAL_BOOKING_DISCLAIMER = (
    "External link — confirm live pricing, availability, and terms directly on the provider site."
)


@dataclass(frozen=True)
class BookingLink:
    """An outbound search or listing link on a travel provider."""

    label: str
    url: str
    provider: str
    link_type: str = "search"  # "listing" | "search" | "official" | "map"


class BookingLinkBuilder:
    """Constructs targeted external search and comparison URLs with context parameters."""

    @staticmethod
    def google_images_search_url(
        entity_name: str,
        destination: str | None = None,
        category: str | None = None,
    ) -> str:
        """Build a descriptive Google Images search URL (no scraping, no API key)."""
        parts = [entity_name.strip()]
        if destination and destination.strip():
            dest = destination.strip()
            if dest.lower() not in entity_name.lower():
                parts.append(dest)
        if category and category.strip():
            cat = category.strip()
            if cat.lower() not in entity_name.lower() and cat.lower() not in (
                "attraction",
                "landmark",
                "experience",
                "activity",
            ):
                parts.append(cat)
        query = " ".join(p for p in parts if p)
        return f"https://www.google.com/search?tbm=isch&q={quote_plus(query)}"

    @staticmethod
    def google_maps_search_url(
        place_name: str,
        destination: str | None = None,
    ) -> str:
        query = f"{place_name.strip()} {destination.strip()}".strip() if destination else place_name
        return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}"

    @classmethod
    def hotel_search_links(
        cls,
        *,
        destination: str,
        hotel_name: str | None = None,
        area: str | None = None,
        checkin: date | None = None,
        checkout: date | None = None,
        guests: int = 1,
        rooms: int = 1,
        listing_url: str | None = None,
        provider_name: str | None = None,
    ) -> list[BookingLink]:
        """Build targeted hotel listing or search comparison URLs."""
        links: list[BookingLink] = []
        if listing_url and listing_url.startswith(("https://", "http://")):
            links.append(
                BookingLink(
                    label=f"View on {provider_name or 'Provider'}",
                    url=listing_url,
                    provider=provider_name or "Provider",
                    link_type="listing",
                )
            )

        query_parts = [hotel_name or "", area or "", destination]
        query = " ".join(p.strip() for p in query_parts if p and p.strip())

        # Booking.com search
        booking_params: dict[str, str | int] = {
            "ss": query,
            "group_adults": max(1, guests),
            "no_rooms": max(1, rooms),
        }
        if checkin:
            booking_params["checkin"] = checkin.isoformat()
        if checkout:
            booking_params["checkout"] = checkout.isoformat()
        links.append(
            BookingLink(
                label="Search Booking.com",
                url=f"https://www.booking.com/searchresults.html?{urlencode(booking_params)}",
                provider="Booking.com",
                link_type="search",
            )
        )

        # Google Hotels search
        gh_params: dict[str, str] = {"q": f"hotels in {query}" if not hotel_name else query}
        if checkin:
            gh_params["checkin"] = checkin.isoformat()
        if checkout:
            gh_params["checkout"] = checkout.isoformat()
        links.append(
            BookingLink(
                label="Compare on Google Hotels",
                url=f"https://www.google.com/travel/hotels?{urlencode(gh_params)}",
                provider="Google Hotels",
                link_type="search",
            )
        )

        # Tripadvisor search
        links.append(
            BookingLink(
                label="Check reviews on Tripadvisor",
                url=f"https://www.tripadvisor.com/Search?q={quote_plus(query)}",
                provider="Tripadvisor",
                link_type="search",
            )
        )
        return links

    @classmethod
    def transport_route_links(
        cls,
        *,
        origin: str | None,
        destination: str,
        mode: str = "flight",
        travel_date: date | None = None,
        listing_url: str | None = None,
        provider_name: str | None = None,
    ) -> list[BookingLink]:
        """Build external search URLs for flights, trains, buses, or multi-modal routes."""
        links: list[BookingLink] = []
        if listing_url and listing_url.startswith(("https://", "http://")):
            links.append(
                BookingLink(
                    label=f"Open {provider_name or 'Booking Site'}",
                    url=listing_url,
                    provider=provider_name or "Provider",
                    link_type="listing",
                )
            )

        origin_clean = (origin or "").strip()
        dest_clean = destination.strip()
        mode_lower = mode.lower()

        if "flight" in mode_lower or "air" in mode_lower:
            route_query = (
                f"Flights from {origin_clean} to {dest_clean}"
                if origin_clean
                else f"Flights to {dest_clean}"
            )
            if travel_date:
                route_query += f" on {travel_date.isoformat()}"
            links.append(
                BookingLink(
                    label="Search Google Flights",
                    url=f"https://www.google.com/travel/flights?q={quote_plus(route_query)}",
                    provider="Google Flights",
                    link_type="search",
                )
            )

        if origin_clean:
            links.append(
                BookingLink(
                    label="Compare routes on Rome2Rio",
                    url=(f"https://www.rome2rio.com/map/{quote(origin_clean)}/{quote(dest_clean)}"),
                    provider="Rome2Rio",
                    link_type="search",
                )
            )

        if "train" in mode_lower or "rail" in mode_lower:
            rail_query = (
                f"trains from {origin_clean} to {dest_clean}"
                if origin_clean
                else f"trains to {dest_clean}"
            )
            links.append(
                BookingLink(
                    label="Search rail schedules",
                    url=f"https://www.google.com/search?q={quote_plus(rail_query)}",
                    provider="Rail Search",
                    link_type="search",
                )
            )

        return links

    @classmethod
    def experience_links(
        cls,
        *,
        name: str,
        destination: str,
        official_url: str | None = None,
        category: str | None = None,
    ) -> list[BookingLink]:
        """Build targeted ticket, tour, or map links for attractions and experiences."""
        links: list[BookingLink] = []
        if official_url and official_url.startswith(("https://", "http://")):
            links.append(
                BookingLink(
                    label="Official / Source page",
                    url=official_url,
                    provider="Source",
                    link_type="official",
                )
            )

        query = f"{name.strip()} {destination.strip()}".strip()
        links.append(
            BookingLink(
                label="View on Google Maps",
                url=cls.google_maps_search_url(name, destination),
                provider="Google Maps",
                link_type="map",
            )
        )
        cat_lower = (category or "").lower()
        if any(k in cat_lower for k in ("food", "restaurant", "dining", "cafe", "market")):
            links.append(
                BookingLink(
                    label="Reviews on Tripadvisor",
                    url=f"https://www.tripadvisor.com/Search?q={quote_plus(query)}",
                    provider="Tripadvisor",
                    link_type="search",
                )
            )
        else:
            links.append(
                BookingLink(
                    label="Tours & tickets on Viator",
                    url=f"https://www.viator.com/searchResults/all?text={quote_plus(query)}",
                    provider="Viator",
                    link_type="search",
                )
            )
            links.append(
                BookingLink(
                    label="Experiences on GetYourGuide",
                    url=f"https://www.getyourguide.com/s/?q={quote_plus(query)}",
                    provider="GetYourGuide",
                    link_type="search",
                )
            )
        return links


__all__ = [
    "EXTERNAL_BOOKING_DISCLAIMER",
    "BookingLink",
    "BookingLinkBuilder",
]
