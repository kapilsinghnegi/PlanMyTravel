"""External booking, comparison, and map discovery link builders.

PlanMyTravel does not perform in-app bookings. This module constructs validated
outbound search and comparison links for hotels, flights/trains, experiences,
restaurants, and maps so travelers can inspect live prices and book directly
on external provider platforms.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, quote_plus, urlencode, urlparse

EXTERNAL_BOOKING_DISCLAIMER = (
    "External link — confirm live pricing, availability, and terms directly on the provider site."
)

_PROVIDER_TEMPLATES: dict[str, str] = {
    "google_images": "https://www.google.com/search?tbm=isch&q={query}",
    "google_maps": "https://www.google.com/maps/search/?api=1&query={query}",
    "google_maps_dir": "https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}",
    "booking_hotels": "https://www.booking.com/searchresults.html?{params}",
    "google_hotels": "https://www.google.com/travel/hotels?{params}",
    "agoda_hotels": "https://www.agoda.com/search?{params}",
    "makemytrip_hotels": "https://www.makemytrip.com/hotels/hotel-listing/?{params}",
    "tripadvisor_search": "https://www.tripadvisor.com/Search?q={query}",
    "google_flights": "https://www.google.com/travel/flights?q={query}",
    "makemytrip_flights": "https://www.google.com/search?q=site:makemytrip.com+{query}",
    "rome2rio_route": "https://www.rome2rio.com/map/{origin}/{destination}",
    "irctc_trains": "https://www.irctc.co.in/nget/train-search",
    "rail_search": "https://www.google.com/search?q={query}",
    "viator_search": "https://www.viator.com/searchResults/all?text={query}",
    "getyourguide_search": "https://www.getyourguide.com/s/?q={query}",
}


def sanitize_external_url(raw: str | None) -> str | None:
    """Validate that an external booking/source URL uses safe HTTP(S) and a public host."""
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate or len(candidate) > 2000 or any(ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if not host or host == "localhost" or host.endswith(".local"):
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            return None
        return candidate
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return None
    return candidate


def _slug_part(value: str) -> str:
    cleaned = "".join(ch if ch.isprintable() else " " for ch in (value or ""))
    # Strip embedded URLs or schemes inside untrusted entity names before URL construction
    if "://" in cleaned or cleaned.lower().startswith("javascript:"):
        cleaned = cleaned.split("://", 1)[0].split(":", 1)[0]
    return " ".join(cleaned.strip().split())


@dataclass(frozen=True)
class BookingLink:
    """An outbound search or listing link on a travel provider."""

    label: str
    url: str
    provider: str
    link_type: str = "search"  # "listing" | "search" | "official" | "map"
    is_external: bool = True
    is_search_link: bool = False
    availability_note: str | None = None

    def __post_init__(self) -> None:
        if not self.is_search_link and self.link_type == "search":
            object.__setattr__(self, "is_search_link", True)
        if self.availability_note is None and self.link_type == "search":
            object.__setattr__(
                self,
                "availability_note",
                "Search link — confirm live availability and total price on provider site.",
            )


class BookingLinkBuilder:
    """Constructs targeted external search and comparison URLs with context parameters."""

    @staticmethod
    def google_images_search_url(
        entity_name: str,
        destination: str | None = None,
        category: str | None = None,
    ) -> str:
        """Build a descriptive Google Images search URL (no scraping, no API key)."""
        parts = [_slug_part(entity_name)]
        if destination and destination.strip():
            dest = _slug_part(destination)
            if dest.lower() not in entity_name.lower():
                parts.append(dest)
        if category and category.strip():
            cat = _slug_part(category)
            if cat.lower() not in entity_name.lower() and cat.lower() not in (
                "attraction",
                "landmark",
                "experience",
                "activity",
            ):
                parts.append(cat)
        query = " ".join(p for p in parts if p) or "travel"
        return _PROVIDER_TEMPLATES["google_images"].format(query=quote_plus(query))

    @staticmethod
    def google_maps_search_url(
        place_name: str,
        destination: str | None = None,
    ) -> str:
        query = (
            f"{_slug_part(place_name)} {_slug_part(destination or '')}".strip()
            if destination
            else _slug_part(place_name)
        )
        return _PROVIDER_TEMPLATES["google_maps"].format(query=quote_plus(query or "destination"))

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
        tier: str | None = None,
    ) -> list[BookingLink]:
        """Build targeted hotel listing or search comparison URLs."""
        links: list[BookingLink] = []
        valid_listing = sanitize_external_url(listing_url)
        if valid_listing:
            links.append(
                BookingLink(
                    label=f"View on {provider_name or 'Provider'}",
                    url=valid_listing,
                    provider=provider_name or "Provider",
                    link_type="listing",
                    is_search_link=False,
                    availability_note="Source listing link — confirm live availability and rates.",
                )
            )

        dest_clean = _slug_part(destination)
        tier_labels = {
            "budget": "budget hotels",
            "midrange": "midrange hotels",
            "premium": "luxury hotels",
        }
        tier_hint = tier_labels.get(tier or "", "")
        query_parts = [
            _slug_part(hotel_name or ""),
            _slug_part(area or ""),
            tier_hint if not hotel_name else "",
            dest_clean,
        ]
        query = " ".join(p for p in query_parts if p) or dest_clean or "hotels"

        booking_params: dict[str, str | int] = {
            "ss": query,
            "group_adults": max(1, guests),
            "no_rooms": max(1, rooms),
        }
        if checkin:
            booking_params["checkin"] = checkin.isoformat()
        if checkout:
            booking_params["checkout"] = checkout.isoformat()
        booking_url = sanitize_external_url(
            _PROVIDER_TEMPLATES["booking_hotels"].format(params=urlencode(booking_params))
        )
        if booking_url:
            links.append(
                BookingLink(
                    label="Search Booking.com",
                    url=booking_url,
                    provider="Booking.com",
                    link_type="search",
                )
            )

        gh_params: dict[str, str] = {"q": f"hotels in {query}" if not hotel_name else query}
        if checkin:
            gh_params["checkin"] = checkin.isoformat()
        if checkout:
            gh_params["checkout"] = checkout.isoformat()
        gh_url = sanitize_external_url(
            _PROVIDER_TEMPLATES["google_hotels"].format(params=urlencode(gh_params))
        )
        if gh_url:
            links.append(
                BookingLink(
                    label="Search Google Hotels",
                    url=gh_url,
                    provider="Google Hotels",
                    link_type="search",
                )
            )

        agoda_params: dict[str, str | int] = {
            "text": query,
            "adults": max(1, guests),
            "rooms": max(1, rooms),
        }
        if checkin:
            agoda_params["checkIn"] = checkin.isoformat()
        if checkin and checkout and checkout > checkin:
            agoda_params["los"] = (checkout - checkin).days
        agoda_url = sanitize_external_url(
            _PROVIDER_TEMPLATES["agoda_hotels"].format(params=urlencode(agoda_params))
        )
        if agoda_url:
            links.append(
                BookingLink(
                    label="Search Agoda",
                    url=agoda_url,
                    provider="Agoda",
                    link_type="search",
                )
            )

        ta_url = sanitize_external_url(
            _PROVIDER_TEMPLATES["tripadvisor_search"].format(query=quote_plus(query))
        )
        if ta_url:
            links.append(
                BookingLink(
                    label="Search reviews on Tripadvisor",
                    url=ta_url,
                    provider="Tripadvisor",
                    link_type="search",
                )
            )

        mmt_params: dict[str, str] = {"searchText": query}
        if checkin:
            mmt_params["checkin"] = checkin.strftime("%m%d%Y")
        if checkout:
            mmt_params["checkout"] = checkout.strftime("%m%d%Y")
        mmt_params["roomStayQualifier"] = f"{max(1, guests)}e0e"
        mmt_url = sanitize_external_url(
            _PROVIDER_TEMPLATES["makemytrip_hotels"].format(params=urlencode(mmt_params))
        )
        if mmt_url:
            links.append(
                BookingLink(
                    label="Search MakeMyTrip",
                    url=mmt_url,
                    provider="MakeMyTrip",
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
        valid_listing = sanitize_external_url(listing_url)
        if valid_listing:
            links.append(
                BookingLink(
                    label=f"Open {provider_name or 'Booking Site'}",
                    url=valid_listing,
                    provider=provider_name or "Provider",
                    link_type="listing",
                )
            )

        origin_clean = _slug_part(origin or "")
        dest_clean = _slug_part(destination)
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
                    url=_PROVIDER_TEMPLATES["google_flights"].format(query=quote_plus(route_query)),
                    provider="Google Flights",
                    link_type="search",
                )
            )
            mmt_flight_query = quote_plus(f"flights {origin_clean} {dest_clean}".strip())
            links.append(
                BookingLink(
                    label="Search MakeMyTrip Flights",
                    url=_PROVIDER_TEMPLATES["makemytrip_flights"].format(query=mmt_flight_query),
                    provider="MakeMyTrip",
                    link_type="search",
                )
            )

        if origin_clean and dest_clean:
            links.append(
                BookingLink(
                    label="Compare routes on Rome2Rio",
                    url=_PROVIDER_TEMPLATES["rome2rio_route"].format(
                        origin=quote(origin_clean),
                        destination=quote(dest_clean),
                    ),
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
            if travel_date:
                rail_query += f" {travel_date.isoformat()}"
            links.append(
                BookingLink(
                    label="Check trains on IRCTC",
                    url=_PROVIDER_TEMPLATES["irctc_trains"],
                    provider="IRCTC",
                    link_type="search",
                )
            )
            links.append(
                BookingLink(
                    label="Search rail schedules",
                    url=_PROVIDER_TEMPLATES["rail_search"].format(query=quote_plus(rail_query)),
                    provider="Rail Search",
                    link_type="search",
                )
            )

        return links

    @classmethod
    def transfer_links(
        cls,
        *,
        origin: str | None,
        destination: str,
        transfer_type: str = "transfer",
        listing_url: str | None = None,
        provider_name: str | None = None,
    ) -> list[BookingLink]:
        """Build external search/route links for airport transfers, cabs, or local transit."""
        links: list[BookingLink] = []
        valid_listing = sanitize_external_url(listing_url)
        if valid_listing:
            links.append(
                BookingLink(
                    label=f"View on {provider_name or 'Provider'}",
                    url=valid_listing,
                    provider=provider_name or "Provider",
                    link_type="listing",
                )
            )
        origin_clean = _slug_part(origin or "")
        dest_clean = _slug_part(destination)
        if origin_clean and dest_clean:
            links.append(
                BookingLink(
                    label="Directions on Google Maps",
                    url=_PROVIDER_TEMPLATES["google_maps_dir"].format(
                        origin=quote_plus(origin_clean),
                        destination=quote_plus(dest_clean),
                    ),
                    provider="Google Maps",
                    link_type="map",
                )
            )
            links.append(
                BookingLink(
                    label="Compare transfers on Rome2Rio",
                    url=_PROVIDER_TEMPLATES["rome2rio_route"].format(
                        origin=quote(origin_clean),
                        destination=quote(dest_clean),
                    ),
                    provider="Rome2Rio",
                    link_type="search",
                )
            )
        elif dest_clean:
            query = f"{_slug_part(transfer_type)} {dest_clean}".strip()
            links.append(
                BookingLink(
                    label="Search on Google Maps",
                    url=cls.google_maps_search_url(query),
                    provider="Google Maps",
                    link_type="map",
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
        valid_official = sanitize_external_url(official_url)
        if valid_official:
            links.append(
                BookingLink(
                    label="Official / Source page",
                    url=valid_official,
                    provider="Source",
                    link_type="official",
                )
            )

        query = f"{_slug_part(name)} {_slug_part(destination)}".strip()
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
                    url=_PROVIDER_TEMPLATES["tripadvisor_search"].format(query=quote_plus(query)),
                    provider="Tripadvisor",
                    link_type="search",
                )
            )
        else:
            links.append(
                BookingLink(
                    label="Tours & tickets on Viator",
                    url=_PROVIDER_TEMPLATES["viator_search"].format(query=quote_plus(query)),
                    provider="Viator",
                    link_type="search",
                )
            )
            links.append(
                BookingLink(
                    label="Experiences on GetYourGuide",
                    url=_PROVIDER_TEMPLATES["getyourguide_search"].format(query=quote_plus(query)),
                    provider="GetYourGuide",
                    link_type="search",
                )
            )
        return links


__all__ = [
    "EXTERNAL_BOOKING_DISCLAIMER",
    "BookingLink",
    "BookingLinkBuilder",
    "sanitize_external_url",
]
