"""External booking, comparison, and map discovery link builders.

PlanMyTravel does not perform in-app bookings. This module constructs validated
outbound search and comparison links for hotels, flights/trains, experiences,
restaurants, and maps so travelers can inspect live prices and book directly
on external provider platforms.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from urllib.parse import quote, quote_plus, urlencode, urlparse

CanonicalBookingLinkType = Literal[
    "direct_booking",
    "official_provider",
    "search_results",
    "informational",
    "unavailable",
]
ACTIONABLE_LINK_TYPES = frozenset({"direct_booking", "official_provider", "search_results"})
NON_ACTIONABLE_LINK_TYPES = frozenset({"informational", "unavailable"})

_INFORMATIONAL_HOST_SUBSTRINGS: tuple[str, ...] = (
    "wikipedia.org",
    "wikivoyage.org",
    "wikitravel.org",
    "lonelyplanet.com",
    "timeout.com",
    "fodors.com",
    "frommers.com",
    "roughguides.com",
    "cntraveler.com",
    "travelandleisure.com",
    "afar.com",
    "culturetrip.com",
    "theculturetrip.com",
    "atlasobscura.com",
    "nomadicmatt.com",
    "japan-guide.com",
    "ricksteves.com",
    "reddit.com",
    "medium.com",
    "quora.com",
    "youtube.com",
    "youtu.be",
    "instagram.com",
    "tiktok.com",
    "pinterest.com",
    "wordpress.com",
    "blogspot.com",
    "substack.com",
    "nytimes.com",
    "theguardian.com",
    "bbc.com",
    "forbes.com",
    "bloomberg.com",
    "nationalgeographic.com",
)
_EDITORIAL_PATH_RE = re.compile(
    r"(?:/|^)(?:blogs?|guides?|articles?|news|magazine|story|stories|itinerary|"
    r"things-to-do|best-[a-z0-9-]+|top-\d+[a-z0-9-]*|wiki|forums?|threads?|"
    r"reviews?|tourism-|showtopic-|attractions-|restaurants-)(?:/|-|$)",
    re.IGNORECASE,
)
_SEARCH_PROVIDER_HOST_PATH_RE = re.compile(
    r"(?:google\.[^/]+/(?:travel|maps|search)|booking\.com/searchresults|hotels\.com/hotel-search|"
    r"agoda\.com/search|makemytrip\.com/(?:hotels|flights)|skyscanner\.|kayak\.|rome2rio\.com|"
    r"omio\.|viator\.com/search|getyourguide\.com/s/|trainline\.com/search|"
    r"tripadvisor\.[^/]+/search)",
    re.IGNORECASE,
)
_DIRECT_BOOKING_HOSTS: tuple[str, ...] = (
    "booking.com",
    "hotels.com",
    "agoda.com",
    "expedia.",
    "makemytrip.com",
    "goibibo.com",
    "irctc.co.in",
    "klook.com",
    "getyourguide.com",
    "viator.com",
    "tiqets.com",
    "smart-ex.jp",
    "jreast.co.jp",
    "jrpass.com",
    "raileurope.",
    "airbnb.",
)
_DIRECT_BOOKING_PATH_RE = re.compile(
    r"(?:/|^)(?:book|booking|reserve|reservation|tickets?|checkout|hotel|property|tours?)(?:/|$)",
    re.IGNORECASE,
)
_AIRPORT_TRANSFER_BOOKING_RE = re.compile(
    r"\b(?:airport\s*(?:transfer|shuttle|express|taxi|bus|train|limousine|rail)|"
    r"narita\s+express|n'ex|haruka\s+express|skyliner|limousine\s+bus|"
    r"(?:to|from)\s+[a-z\s]*airport)\b",
    re.IGNORECASE,
)
_RAIL_BOOKING_RE = re.compile(
    r"\b(?:train|rail|shinkansen|bullet\s+train|eurostar|tgv|amtrak|irctc|"
    r"rail\s+pass|jr\s+pass|railjet|thalys|italo|frecciarossa)\b",
    re.IGNORECASE,
)
_FLIGHT_BOOKING_RE = re.compile(
    r"\b(?:flight|flights|airfare|airline|nonstop\s+air|domestic\s+flight|"
    r"international\s+flight|fly\s+to)\b",
    re.IGNORECASE,
)
_INTERCITY_BOOKING_RE = re.compile(
    r"\b(?:intercity|bus|coach|ferry|day_trip_transport|day\s+trip\s+transport|excursion\s+transport)\b",
    re.IGNORECASE,
)
_LOCAL_TRANSPORT_BOOKING_RE = re.compile(
    r"\b(?:local_transport|local\s+transport|local\s+transit|metro|subway|tram|"
    r"taxi|cab|rideshare|railway_transfer|station\s+transfer|city\s+pass|"
    r"ic\s+card|suica|pasmo|icoca|metro\s+card|local\s+ferry)\b",
    re.IGNORECASE,
)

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


def sanitize_external_url(
    raw: str | None,
    *,
    disallowed_hosts: set[str] | frozenset[str] | None = None,
) -> str | None:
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
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if parsed.username or parsed.password:
        return None
    host = (parsed.hostname or "").lower()
    if not host or host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
        return None
    if disallowed_hosts and host in disallowed_hosts:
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


def app_disallowed_hosts(
    frontend_url: str | None = None,
    cors_origins: list[str] | None = None,
) -> set[str]:
    """Extract internal application hostnames that must not act as external booking links."""
    hosts: set[str] = {"localhost", "127.0.0.1", "0.0.0.0"}
    candidates = [frontend_url or "", *(cors_origins or [])]
    for raw in candidates:
        if not raw:
            continue
        try:
            parsed = urlparse(raw.strip())
        except ValueError:
            continue
        if parsed.hostname:
            hosts.add(parsed.hostname.lower())
    return hosts


def validate_external_booking_url(
    raw: str | None,
    *,
    disallowed_hosts: set[str] | frozenset[str] | None = None,
) -> str | None:
    """Validate user-provided booking URL, raising ValueError if unsafe or malformed."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    safe = sanitize_external_url(cleaned, disallowed_hosts=disallowed_hosts)
    if safe is None:
        raise ValueError(
            "Booking URL must be a valid public http:// or https:// URL "
            "and cannot target internal app hosts."
        )
    return safe


def _slug_part(value: str) -> str:
    cleaned = "".join(ch if ch.isprintable() else " " for ch in (value or ""))
    # Strip embedded URLs or schemes inside untrusted entity names before URL construction
    if "://" in cleaned or cleaned.lower().startswith("javascript:"):
        cleaned = cleaned.split("://", 1)[0].split(":", 1)[0]
    return " ".join(cleaned.strip().split())


def is_informational_url(url: str | None) -> bool:
    """Return True when a public HTTP(S) URL points to a guide, wiki, blog, or review page."""
    safe = sanitize_external_url(url)
    if not safe:
        return False
    parsed = urlparse(safe)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    query = (parsed.query or "").lower()
    if host.startswith("blog.") or any(dom in host for dom in _INFORMATIONAL_HOST_SUBSTRINGS):
        return True
    if "tripadvisor." in host and "/search" not in path:
        return True
    if _EDITORIAL_PATH_RE.search(path):
        return True
    if "wikipedia" in query or "wikivoyage" in query:
        return True
    return False


def classify_external_link_url(
    url: str | None,
    *,
    link_type: str | None = None,
    provider: str | None = None,
    is_search_link: bool = False,
    disallowed_hosts: set[str] | frozenset[str] | None = None,
) -> CanonicalBookingLinkType:
    """Classify an external link into a canonical honesty-preserving link type."""
    safe = sanitize_external_url(url, disallowed_hosts=disallowed_hosts)
    if not safe:
        return "unavailable"

    raw_lt = (link_type or "").strip().lower()
    prov_low = (provider or "").strip().lower()
    if raw_lt == "unavailable":
        return "unavailable"

    parsed = urlparse(safe)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    host_and_path = f"{host}{path}"

    # 1. Informational blogs, guides, wikis, forums, and review aggregators never count as booking
    is_info_prov = bool(
        re.search(
            r"\b(?:wikipedia|wikivoyage|lonely\s+planet|blog|travel\s+guide|wiki)\b",
            prov_low,
        )
    )
    if is_informational_url(safe) or raw_lt == "informational" or is_info_prov:
        return "informational"

    # 2. Search comparison / route discovery links
    if (
        is_search_link
        or raw_lt in {"search", "search_results", "map", "map_search", "route_search"}
        or _SEARCH_PROVIDER_HOST_PATH_RE.search(host_and_path)
    ):
        return "search_results"

    # 3. Direct booking / ticketing pages vs official operator/venue portals
    is_ota = any(dom in host for dom in _DIRECT_BOOKING_HOSTS)
    if raw_lt == "direct_booking" or (is_ota and (_DIRECT_BOOKING_PATH_RE.search(path) or is_ota)):
        return "direct_booking"
    if raw_lt in {"official", "official_provider", "listing"}:
        return "direct_booking" if is_ota else "official_provider"
    return "official_provider"


def partition_booking_and_informational_links(
    links: list[Any],
    *,
    disallowed_hosts: set[str] | frozenset[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separate actionable booking links from informational references and drop unsafe URLs."""
    actionable: list[dict[str, Any]] = []
    informational: list[dict[str, Any]] = []
    seen_action: set[str] = set()
    seen_info: set[str] = set()

    for item in links:
        is_dict = isinstance(item, dict)
        raw_url = item.get("url") if is_dict else getattr(item, "url", None)
        safe = sanitize_external_url(raw_url, disallowed_hosts=disallowed_hosts)
        if not safe:
            continue
        raw_lt = item.get("link_type") if is_dict else getattr(item, "link_type", None)
        raw_prov = item.get("provider") if is_dict else getattr(item, "provider", None)
        raw_lbl = item.get("label") if is_dict else getattr(item, "label", None)
        raw_search = item.get("is_search_link") if is_dict else getattr(
            item, "is_search_link", False
        )
        raw_note = (
            item.get("availability_note")
            if is_dict
            else getattr(item, "availability_note", None)
        )
        provider = str(raw_prov or "Provider")
        label = str(raw_lbl or "View option")
        is_search = bool(raw_search)
        note = raw_note

        canonical_lt = classify_external_link_url(
            safe,
            link_type=str(raw_lt) if raw_lt is not None else None,
            provider=provider,
            is_search_link=is_search,
            disallowed_hosts=disallowed_hosts,
        )
        if canonical_lt == "unavailable":
            continue

        entry: dict[str, Any] = {
            "label": label[:120],
            "url": safe,
            "provider": provider[:80],
            "link_type": canonical_lt,
            "is_external": True,
            "is_search_link": canonical_lt == "search_results",
            "availability_note": note,
        }
        if canonical_lt == "informational":
            if safe not in seen_info:
                seen_info.add(safe)
                informational.append(entry)
        elif safe not in seen_action:
            seen_action.add(safe)
            actionable.append(entry)

    # Sort actionable links so direct booking precedes official provider precedes search results
    priority = {"direct_booking": 0, "official_provider": 1, "search_results": 2}
    actionable.sort(key=lambda d: priority.get(d["link_type"], 3))
    return actionable[:6], informational[:6]


def classify_transport_booking(
    title: str,
    *,
    mode: str | None = None,
    description: str | None = None,
    transfer_category: str | None = None,
) -> str:
    """Classify a transport item cleanly without mislabeling airport transfers as flights."""
    tc = (transfer_category or "").strip().lower()
    text = " ".join(part for part in (title, mode or "", description or "", tc) if part).strip()

    if tc == "airport_transfer" or _AIRPORT_TRANSFER_BOOKING_RE.search(text):
        return "airport_transfers"
    if _FLIGHT_BOOKING_RE.search(text):
        return "flights"
    if tc in {"railway_transfer", "local_transit", "local_transport"} or (
        _LOCAL_TRANSPORT_BOOKING_RE.search(text) and not _RAIL_BOOKING_RE.search(text)
    ):
        return "local_transport"
    if _RAIL_BOOKING_RE.search(text):
        return "rail_journeys"
    if tc in {"day_trip_transport", "car_rental"} or _INTERCITY_BOOKING_RE.search(text):
        return "intercity_transport"
    return "other_transport"


@dataclass(frozen=True)
class BookingLink:
    """An outbound search, provider, or informational link."""

    label: str
    url: str
    provider: str
    link_type: str = "search_results"
    is_external: bool = True
    is_search_link: bool = False
    availability_note: str | None = None

    def __post_init__(self) -> None:
        canonical = classify_external_link_url(
            self.url,
            link_type=self.link_type,
            provider=self.provider,
            is_search_link=self.is_search_link,
        )
        object.__setattr__(self, "link_type", canonical)
        if canonical == "search_results":
            object.__setattr__(self, "is_search_link", True)
            if self.availability_note is None:
                object.__setattr__(
                    self,
                    "availability_note",
                    "Search results — confirm live availability and total price on provider site.",
                )
        elif canonical == "informational" and self.availability_note is None:
            object.__setattr__(
                self,
                "availability_note",
                "Informational guide or reference — not a direct reservation link.",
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
        if valid_listing and classify_external_link_url(valid_listing) in (
            "direct_booking",
            "official_provider",
        ):
            links.append(
                BookingLink(
                    label=f"View on {provider_name or 'Provider'}",
                    url=valid_listing,
                    provider=provider_name or "Provider",
                    link_type=classify_external_link_url(valid_listing, link_type="listing"),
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
        include_indian_providers: bool = True,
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
            if include_indian_providers:
                mmt_flight_query = quote_plus(f"flights {origin_clean} {dest_clean}".strip())
                links.append(
                    BookingLink(
                        label="Search MakeMyTrip Flights",
                        url=_PROVIDER_TEMPLATES["makemytrip_flights"].format(
                            query=mmt_flight_query
                        ),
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
            if include_indian_providers:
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

        if any(k in mode_lower for k in ("bus", "coach", "ferry")):
            bus_query = (
                f"{mode_lower} from {origin_clean} to {dest_clean}"
                if origin_clean
                else f"{mode_lower} to {dest_clean}"
            )
            if travel_date:
                bus_query += f" {travel_date.isoformat()}"
            links.append(
                BookingLink(
                    label="Search bus & ferry schedules",
                    url=_PROVIDER_TEMPLATES["rail_search"].format(query=quote_plus(bus_query)),
                    provider="Transit Search",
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
        if valid_listing and classify_external_link_url(valid_listing) in (
            "direct_booking",
            "official_provider",
        ):
            links.append(
                BookingLink(
                    label=f"View on {provider_name or 'Provider'}",
                    url=valid_listing,
                    provider=provider_name or "Provider",
                    link_type=classify_external_link_url(valid_listing, link_type="listing"),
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
    def informational_links_for_urls(
        cls,
        urls: list[str],
        *,
        disallowed_hosts: set[str] | frozenset[str] | None = None,
    ) -> list[BookingLink]:
        """Collect sanitized informational reference links separately from booking links."""
        out: list[BookingLink] = []
        seen: set[str] = set()
        for raw in urls:
            safe = sanitize_external_url(raw, disallowed_hosts=disallowed_hosts)
            if not safe or safe in seen:
                continue
            canonical = classify_external_link_url(safe, disallowed_hosts=disallowed_hosts)
            if canonical != "informational":
                continue
            seen.add(safe)
            host = (urlparse(safe).hostname or "Source").replace("www.", "")
            out.append(
                BookingLink(
                    label=f"Reference on {host}",
                    url=safe,
                    provider=host,
                    link_type="informational",
                    is_external=True,
                    is_search_link=False,
                )
            )
            if len(out) >= 4:
                break
        return out

    @classmethod
    def experience_links(
        cls,
        *,
        name: str,
        destination: str,
        official_url: str | None = None,
        category: str | None = None,
    ) -> list[BookingLink]:
        """Build targeted ticket, tour, or map links without mislabeling blogs/guides."""
        links: list[BookingLink] = []
        valid_official = sanitize_external_url(official_url)
        if valid_official:
            official_type = classify_external_link_url(valid_official, link_type="official")
            if official_type in ("direct_booking", "official_provider"):
                host = (urlparse(valid_official).hostname or "Official").replace("www.", "")
                links.append(
                    BookingLink(
                        label="Direct booking"
                        if official_type == "direct_booking"
                        else f"Official site ({host})",
                        url=valid_official,
                        provider=host if official_type == "official_provider" else "Provider",
                        link_type=official_type,
                    )
                )

        query = f"{_slug_part(name)} {_slug_part(destination)}".strip()
        cat_lower = (category or "").lower()
        if any(k in cat_lower for k in ("food", "restaurant", "dining", "cafe", "market")):
            links.append(
                BookingLink(
                    label="Find location on Google Maps",
                    url=cls.google_maps_search_url(name, destination),
                    provider="Google Maps",
                    link_type="search_results",
                )
            )
            return links

        links.append(
            BookingLink(
                label="Tours & tickets on Viator",
                url=_PROVIDER_TEMPLATES["viator_search"].format(query=quote_plus(query)),
                provider="Viator",
                link_type="search_results",
            )
        )
        links.append(
            BookingLink(
                label="Experiences on GetYourGuide",
                url=_PROVIDER_TEMPLATES["getyourguide_search"].format(query=quote_plus(query)),
                provider="GetYourGuide",
                link_type="search_results",
            )
        )
        links.append(
            BookingLink(
                label="View on Google Maps",
                url=cls.google_maps_search_url(name, destination),
                provider="Google Maps",
                link_type="search_results",
            )
        )
        return links


__all__ = [
    "ACTIONABLE_LINK_TYPES",
    "EXTERNAL_BOOKING_DISCLAIMER",
    "NON_ACTIONABLE_LINK_TYPES",
    "BookingLink",
    "BookingLinkBuilder",
    "CanonicalBookingLinkType",
    "app_disallowed_hosts",
    "classify_external_link_url",
    "classify_transport_booking",
    "is_informational_url",
    "partition_booking_and_informational_links",
    "sanitize_external_url",
    "validate_external_booking_url",
]
