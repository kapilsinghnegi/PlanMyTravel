"""Canonical geographic hierarchy, destination scope analysis, and coordinate validation.

Distinguishes countries, administrative regions/states/provinces, cities, localities,
and individual venues/POIs without silently promoting countries to cities or inventing
synthetic coordinates.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from planmytravel.planning.geo.distance import DistanceCalculator

LocationType = Literal["country", "region", "city", "locality", "venue"]
CoordinateSource = Literal["user", "provider", "research_evidence", "unknown"]
CoordinateConfidence = Literal["high", "medium", "low", "unknown"]
DestinationScopeMode = Literal["auto", "multi_region", "country_wide"]

_COUNTRY_ALIASES: dict[str, tuple[str, str]] = {
    "afghanistan": ("AF", "Afghanistan"),
    "albania": ("AL", "Albania"),
    "algeria": ("DZ", "Algeria"),
    "andorra": ("AD", "Andorra"),
    "argentina": ("AR", "Argentina"),
    "armenia": ("AM", "Armenia"),
    "australia": ("AU", "Australia"),
    "austria": ("AT", "Austria"),
    "azerbaijan": ("AZ", "Azerbaijan"),
    "bahamas": ("BS", "Bahamas"),
    "bahrain": ("BH", "Bahrain"),
    "bangladesh": ("BD", "Bangladesh"),
    "barbados": ("BB", "Barbados"),
    "belgium": ("BE", "Belgium"),
    "belize": ("BZ", "Belize"),
    "bhutan": ("BT", "Bhutan"),
    "bolivia": ("BO", "Bolivia"),
    "bosnia and herzegovina": ("BA", "Bosnia and Herzegovina"),
    "botswana": ("BW", "Botswana"),
    "brazil": ("BR", "Brazil"),
    "brunei": ("BN", "Brunei"),
    "bulgaria": ("BG", "Bulgaria"),
    "cambodia": ("KH", "Cambodia"),
    "canada": ("CA", "Canada"),
    "chile": ("CL", "Chile"),
    "china": ("CN", "China"),
    "colombia": ("CO", "Colombia"),
    "costa rica": ("CR", "Costa Rica"),
    "croatia": ("HR", "Croatia"),
    "cuba": ("CU", "Cuba"),
    "cyprus": ("CY", "Cyprus"),
    "czech republic": ("CZ", "Czechia"),
    "czechia": ("CZ", "Czechia"),
    "denmark": ("DK", "Denmark"),
    "dominican republic": ("DO", "Dominican Republic"),
    "ecuador": ("EC", "Ecuador"),
    "egypt": ("EG", "Egypt"),
    "estonia": ("EE", "Estonia"),
    "ethiopia": ("ET", "Ethiopia"),
    "fiji": ("FJ", "Fiji"),
    "finland": ("FI", "Finland"),
    "france": ("FR", "France"),
    "germany": ("DE", "Germany"),
    "ghana": ("GH", "Ghana"),
    "greece": ("GR", "Greece"),
    "guatemala": ("GT", "Guatemala"),
    "hungary": ("HU", "Hungary"),
    "iceland": ("IS", "Iceland"),
    "india": ("IN", "India"),
    "indonesia": ("ID", "Indonesia"),
    "iran": ("IR", "Iran"),
    "iraq": ("IQ", "Iraq"),
    "ireland": ("IE", "Ireland"),
    "israel": ("IL", "Israel"),
    "italy": ("IT", "Italy"),
    "jamaica": ("JM", "Jamaica"),
    "japan": ("JP", "Japan"),
    "jordan": ("JO", "Jordan"),
    "kazakhstan": ("KZ", "Kazakhstan"),
    "kenya": ("KE", "Kenya"),
    "kuwait": ("KW", "Kuwait"),
    "kyrgyzstan": ("KG", "Kyrgyzstan"),
    "laos": ("LA", "Laos"),
    "latvia": ("LV", "Latvia"),
    "lebanon": ("LB", "Lebanon"),
    "lithuania": ("LT", "Lithuania"),
    "luxembourg": ("LU", "Luxembourg"),
    "madagascar": ("MG", "Madagascar"),
    "malaysia": ("MY", "Malaysia"),
    "maldives": ("MV", "Maldives"),
    "malta": ("MT", "Malta"),
    "mauritius": ("MU", "Mauritius"),
    "mexico": ("MX", "Mexico"),
    "mongolia": ("MN", "Mongolia"),
    "montenegro": ("ME", "Montenegro"),
    "morocco": ("MA", "Morocco"),
    "myanmar": ("MM", "Myanmar"),
    "namibia": ("NA", "Namibia"),
    "nepal": ("NP", "Nepal"),
    "netherlands": ("NL", "Netherlands"),
    "new zealand": ("NZ", "New Zealand"),
    "nicaragua": ("NI", "Nicaragua"),
    "nigeria": ("NG", "Nigeria"),
    "north macedonia": ("MK", "North Macedonia"),
    "norway": ("NO", "Norway"),
    "oman": ("OM", "Oman"),
    "pakistan": ("PK", "Pakistan"),
    "panama": ("PA", "Panama"),
    "paraguay": ("PY", "Paraguay"),
    "peru": ("PE", "Peru"),
    "philippines": ("PH", "Philippines"),
    "poland": ("PL", "Poland"),
    "portugal": ("PT", "Portugal"),
    "qatar": ("QA", "Qatar"),
    "romania": ("RO", "Romania"),
    "russia": ("RU", "Russia"),
    "rwanda": ("RW", "Rwanda"),
    "saudi arabia": ("SA", "Saudi Arabia"),
    "senegal": ("SN", "Senegal"),
    "serbia": ("RS", "Serbia"),
    "seychelles": ("SC", "Seychelles"),
    "singapore": ("SG", "Singapore"),
    "slovakia": ("SK", "Slovakia"),
    "slovenia": ("SI", "Slovenia"),
    "south africa": ("ZA", "South Africa"),
    "south korea": ("KR", "South Korea"),
    "republic of korea": ("KR", "South Korea"),
    "korea": ("KR", "South Korea"),
    "spain": ("ES", "Spain"),
    "sri lanka": ("LK", "Sri Lanka"),
    "sweden": ("SE", "Sweden"),
    "switzerland": ("CH", "Switzerland"),
    "taiwan": ("TW", "Taiwan"),
    "tanzania": ("TZ", "Tanzania"),
    "thailand": ("TH", "Thailand"),
    "tunisia": ("TN", "Tunisia"),
    "turkey": ("TR", "Turkey"),
    "turkiye": ("TR", "Turkey"),
    "uganda": ("UG", "Uganda"),
    "ukraine": ("UA", "Ukraine"),
    "united arab emirates": ("AE", "United Arab Emirates"),
    "uae": ("AE", "United Arab Emirates"),
    "united kingdom": ("GB", "United Kingdom"),
    "uk": ("GB", "United Kingdom"),
    "u.k.": ("GB", "United Kingdom"),
    "great britain": ("GB", "United Kingdom"),
    "britain": ("GB", "United Kingdom"),
    "united states": ("US", "United States"),
    "united states of america": ("US", "United States"),
    "usa": ("US", "United States"),
    "u.s.a.": ("US", "United States"),
    "u.s.": ("US", "United States"),
    "uruguay": ("UY", "Uruguay"),
    "uzbekistan": ("UZ", "Uzbekistan"),
    "vietnam": ("VN", "Vietnam"),
    "zambia": ("ZM", "Zambia"),
    "zimbabwe": ("ZW", "Zimbabwe"),
}

# Administrative regions / states / provinces / island regions paired cleanly with country
_KNOWN_REGIONS: dict[str, tuple[str, str, str]] = {
    # Japan
    "hokkaido": ("Hokkaido", "JP", "Japan"),
    "okinawa": ("Okinawa", "JP", "Japan"),
    "kyushu": ("Kyushu", "JP", "Japan"),
    "kansai": ("Kansai", "JP", "Japan"),
    "kanto": ("Kanto", "JP", "Japan"),
    "tohoku": ("Tohoku", "JP", "Japan"),
    "chubu": ("Chubu", "JP", "Japan"),
    "chugoku": ("Chugoku", "JP", "Japan"),
    "shikoku": ("Shikoku", "JP", "Japan"),
    "honshu": ("Honshu", "JP", "Japan"),
    "japanese alps": ("Japanese Alps", "JP", "Japan"),
    # India
    "kerala": ("Kerala", "IN", "India"),
    "rajasthan": ("Rajasthan", "IN", "India"),
    "goa": ("Goa", "IN", "India"),
    "uttarakhand": ("Uttarakhand", "IN", "India"),
    "himachal pradesh": ("Himachal Pradesh", "IN", "India"),
    "himachal": ("Himachal Pradesh", "IN", "India"),
    "ladakh": ("Ladakh", "IN", "India"),
    "kashmir": ("Kashmir", "IN", "India"),
    "jammu and kashmir": ("Jammu and Kashmir", "IN", "India"),
    "tamil nadu": ("Tamil Nadu", "IN", "India"),
    "karnataka": ("Karnataka", "IN", "India"),
    "maharashtra": ("Maharashtra", "IN", "India"),
    "gujarat": ("Gujarat", "IN", "India"),
    "assam": ("Assam", "IN", "India"),
    "sikkim": ("Sikkim", "IN", "India"),
    "meghalaya": ("Meghalaya", "IN", "India"),
    "arunachal pradesh": ("Arunachal Pradesh", "IN", "India"),
    "west bengal": ("West Bengal", "IN", "India"),
    "uttar pradesh": ("Uttar Pradesh", "IN", "India"),
    "madhya pradesh": ("Madhya Pradesh", "IN", "India"),
    "odisha": ("Odisha", "IN", "India"),
    "punjab": ("Punjab", "IN", "India"),
    "andaman and nicobar": ("Andaman and Nicobar", "IN", "India"),
    "andaman": ("Andaman and Nicobar", "IN", "India"),
    # Europe & UK
    "tuscany": ("Tuscany", "IT", "Italy"),
    "sicily": ("Sicily", "IT", "Italy"),
    "sardinia": ("Sardinia", "IT", "Italy"),
    "lombardy": ("Lombardy", "IT", "Italy"),
    "piedmont": ("Piedmont", "IT", "Italy"),
    "veneto": ("Veneto", "IT", "Italy"),
    "amalfi coast": ("Amalfi Coast", "IT", "Italy"),
    "umbria": ("Umbria", "IT", "Italy"),
    "puglia": ("Puglia", "IT", "Italy"),
    "provence": ("Provence", "FR", "France"),
    "normandy": ("Normandy", "FR", "France"),
    "brittany": ("Brittany", "FR", "France"),
    "alsace": ("Alsace", "FR", "France"),
    "loire valley": ("Loire Valley", "FR", "France"),
    "french riviera": ("French Riviera", "FR", "France"),
    "cote d'azur": ("Cote d'Azur", "FR", "France"),
    "andalusia": ("Andalusia", "ES", "Spain"),
    "catalonia": ("Catalonia", "ES", "Spain"),
    "galicia": ("Galicia", "ES", "Spain"),
    "basque country": ("Basque Country", "ES", "Spain"),
    "bavaria": ("Bavaria", "DE", "Germany"),
    "black forest": ("Black Forest", "DE", "Germany"),
    "scottish highlands": ("Scottish Highlands", "GB", "United Kingdom"),
    "scotland": ("Scotland", "GB", "United Kingdom"),
    "wales": ("Wales", "GB", "United Kingdom"),
    "england": ("England", "GB", "United Kingdom"),
    "northern ireland": ("Northern Ireland", "GB", "United Kingdom"),
    "lake district": ("Lake District", "GB", "United Kingdom"),
    "cotswolds": ("Cotswolds", "GB", "United Kingdom"),
    "cornwall": ("Cornwall", "GB", "United Kingdom"),
    # North America & Oceania
    "california": ("California", "US", "United States"),
    "florida": ("Florida", "US", "United States"),
    "texas": ("Texas", "US", "United States"),
    "hawaii": ("Hawaii", "US", "United States"),
    "alaska": ("Alaska", "US", "United States"),
    "colorado": ("Colorado", "US", "United States"),
    "arizona": ("Arizona", "US", "United States"),
    "utah": ("Utah", "US", "United States"),
    "oregon": ("Oregon", "US", "United States"),
    "new england": ("New England", "US", "United States"),
    "pacific northwest": ("Pacific Northwest", "US", "United States"),
    "ontario": ("Ontario", "CA", "Canada"),
    "quebec": ("Quebec", "CA", "Canada"),
    "british columbia": ("British Columbia", "CA", "Canada"),
    "alberta": ("Alberta", "CA", "Canada"),
    "queensland": ("Queensland", "AU", "Australia"),
    "new south wales": ("New South Wales", "AU", "Australia"),
    "tasmania": ("Tasmania", "AU", "Australia"),
    "south island": ("South Island", "NZ", "New Zealand"),
    "north island": ("North Island", "NZ", "New Zealand"),
    # Asia-Pacific regions
    "bali": ("Bali", "ID", "Indonesia"),
    "java": ("Java", "ID", "Indonesia"),
    "lombok": ("Lombok", "ID", "Indonesia"),
    "jeju": ("Jeju", "KR", "South Korea"),
    "northern thailand": ("Northern Thailand", "TH", "Thailand"),
}

# Region/state names that should ONLY resolve when explicitly paired with a parent country
_CONTEXT_ONLY_REGIONS: dict[str, tuple[str, str]] = {
    "victoria": ("Victoria", "AU"),
    "georgia": ("Georgia", "US"),
    "la": ("Louisiana", "US"),
    "new york": ("New York", "US"),
    "washington": ("Washington", "US"),
    "andalucia": ("Andalusia", "ES"),
}

# Well-known multi-region/prefecture suffixes or descriptors
_BROAD_REGION_KEYWORDS = (
    "region",
    "province",
    "prefecture",
    "state",
    "district",
    "islands",
    "peninsula",
    "highlands",
    "coast",
    "valley",
    "alps",
    "archipelago",
    "north ",
    "south ",
    "east ",
    "west ",
    "northern ",
    "southern ",
    "eastern ",
    "western ",
    "central ",
)

_MULTI_DEST_SPLIT_RE = re.compile(r"\s*(?:\band\b|&|->|\+|/|\|)\s*", re.IGNORECASE)

# Unambiguous major cities used ONLY to distinguish comma-separated multi-city
# pairs (e.g. "Jaipur, Udaipur") from locality/city pairs (e.g. "Shinjuku, Tokyo").
_KNOWN_MAJOR_CITIES: frozenset[str] = frozenset(
    {
        # India
        "delhi",
        "new delhi",
        "mumbai",
        "bengaluru",
        "bangalore",
        "chennai",
        "kolkata",
        "hyderabad",
        "pune",
        "ahmedabad",
        "jaipur",
        "udaipur",
        "jodhpur",
        "jaisalmer",
        "pushkar",
        "agra",
        "varanasi",
        "amritsar",
        "kochi",
        "mysuru",
        "mysore",
        "shimla",
        "manali",
        "leh",
        "srinagar",
        "rishikesh",
        "haridwar",
        "dehradun",
        "darjeeling",
        "gangtok",
        # Asia-Pacific
        "tokyo",
        "kyoto",
        "osaka",
        "hiroshima",
        "nara",
        "hakone",
        "nikko",
        "sapporo",
        "fukuoka",
        "bangkok",
        "chiang mai",
        "phuket",
        "krabi",
        "pattaya",
        "singapore",
        "kuala lumpur",
        "penang",
        "hanoi",
        "ho chi minh city",
        "da nang",
        "siem reap",
        "seoul",
        "busan",
        "taipei",
        "hong kong",
        "dubai",
        "abu dhabi",
        "sydney",
        "melbourne",
        # Europe & Americas
        "london",
        "edinburgh",
        "paris",
        "nice",
        "lyon",
        "rome",
        "florence",
        "venice",
        "milan",
        "naples",
        "barcelona",
        "madrid",
        "seville",
        "lisbon",
        "porto",
        "amsterdam",
        "berlin",
        "munich",
        "prague",
        "vienna",
        "budapest",
        "zurich",
        "geneva",
        "istanbul",
        "athens",
        "new york",
        "los angeles",
        "san francisco",
        "chicago",
        "boston",
        "miami",
        "toronto",
        "vancouver",
    }
)


def _is_known_city_token(token: str) -> bool:
    key = _canonical_key(token)
    if not key:
        return False
    return (
        key in _KNOWN_MAJOR_CITIES
        and lookup_country(token) is None
        and _lookup_region(token) is None
    )


def sanitize_coordinates(
    latitude: float | int | None,
    longitude: float | int | None,
    *,
    source: CoordinateSource = "unknown",
    confidence: CoordinateConfidence = "unknown",
    reject_null_island: bool = True,
) -> tuple[float | None, float | None, CoordinateSource, CoordinateConfidence]:
    """Validate coordinates, returning (None, None, 'unknown', 'unknown') if invalid."""
    if latitude is None or longitude is None:
        return None, None, "unknown", "unknown"
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        return None, None, "unknown", "unknown"
    if not (isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))):
        return None, None, "unknown", "unknown"
    lat_f = float(latitude)
    lon_f = float(longitude)
    if math.isnan(lat_f) or math.isnan(lon_f) or math.isinf(lat_f) or math.isinf(lon_f):
        return None, None, "unknown", "unknown"
    if not DistanceCalculator.is_valid_coordinate(lat_f, lon_f):
        return None, None, "unknown", "unknown"
    if reject_null_island and abs(lat_f) < 1e-6 and abs(lon_f) < 1e-6:
        return None, None, "unknown", "unknown"
    eff_source: CoordinateSource = source if source != "unknown" else "provider"
    eff_conf: CoordinateConfidence = confidence if confidence != "unknown" else "medium"
    return round(lat_f, 6), round(lon_f, 6), eff_source, eff_conf


def _clean_segment(text: str) -> str:
    return " ".join(text.strip().split())


def _canonical_key(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", text.lower())
    return " ".join(cleaned.split())


def lookup_country(token: str) -> tuple[str, str] | None:
    """Resolve an explicit country name/alias to (ISO_ALPHA_2, canonical_country_name)."""
    cleaned = _clean_segment(token).lower().strip(".,")
    if cleaned in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[cleaned]
    return None


def _lookup_region(token: str, *, country_code: str | None = None) -> tuple[str, str, str] | None:
    cleaned = _clean_segment(token).lower().strip(".,")
    if cleaned in _KNOWN_REGIONS:
        r_name, r_cc, r_cname = _KNOWN_REGIONS[cleaned]
        if country_code is None or r_cc == country_code:
            return r_name, r_cc, r_cname
    if country_code is not None and cleaned in _CONTEXT_ONLY_REGIONS:
        r_name, r_cc = _CONTEXT_ONLY_REGIONS[cleaned]
        if r_cc == country_code:
            c_name = next((v[1] for v in _COUNTRY_ALIASES.values() if v[0] == r_cc), r_cc)
            return r_name, r_cc, c_name
    return None


class NormalizedLocation(BaseModel):
    """Canonical multi-level geographic location."""

    model_config = ConfigDict(extra="ignore")

    name: str
    normalized_name: str
    raw_text: str | None = None
    location_type: LocationType = "city"
    country_code: str | None = None
    country_name: str | None = None
    admin_region: str | None = None
    city: str | None = None
    locality: str | None = None
    parent_location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    coordinate_source: CoordinateSource = "unknown"
    coordinate_confidence: CoordinateConfidence = "unknown"

    @model_validator(mode="after")
    def _validate_coordinates_and_broad_level(self) -> NormalizedLocation:
        lat, lon, src, conf = sanitize_coordinates(
            self.latitude,
            self.longitude,
            source=self.coordinate_source,
            confidence=self.coordinate_confidence,
        )
        # Never fabricate or retain point coordinates on country-level entities
        if self.location_type == "country":
            lat, lon, src, conf = None, None, "unknown", "unknown"
        self.latitude = lat
        self.longitude = lon
        self.coordinate_source = src
        self.coordinate_confidence = conf
        return self

    def display_label(self) -> str:
        """Human-readable label preserving hierarchy without inventing synthetic areas."""
        if self.location_type == "country":
            return self.country_name or self.name
        parts: list[str] = [self.name]
        if self.city and self.city.lower() != self.name.lower():
            parts.append(self.city)
        if self.admin_region and self.admin_region.lower() not in {p.lower() for p in parts}:
            parts.append(self.admin_region)
        if self.country_name and self.country_name.lower() not in {p.lower() for p in parts}:
            parts.append(self.country_name)
        return ", ".join(parts)


class DestinationScopeAnalysis(BaseModel):
    """Evaluated destination hierarchy and itinerary specificity requirements."""

    model_config = ConfigDict(extra="ignore")

    primary: NormalizedLocation | None = None
    confirmed_locations: list[NormalizedLocation] = []
    suggested_locations: list[NormalizedLocation] = []
    is_broad_destination: bool = False
    is_multi_destination: bool = False
    requires_specificity: bool = False
    allows_country_wide: bool = False
    scope_mode: DestinationScopeMode = "auto"
    specificity_message: str | None = None


def parse_destination_location(
    raw: str | None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    coordinate_source: CoordinateSource = "unknown",
    coordinate_confidence: CoordinateConfidence = "unknown",
) -> NormalizedLocation | None:
    """Parse a destination string cleanly without inventing missing parent countries."""
    text = _clean_segment(raw or "")
    if not text:
        return None

    parts = [_clean_segment(p) for p in text.split(",") if _clean_segment(p)]
    if not parts:
        return None

    # 1. Single-token destination: check Country -> Region -> City (never guess country for cities!)
    if len(parts) == 1:
        tok = parts[0]
        country = lookup_country(tok)
        if country is not None:
            cc, cname = country
            return NormalizedLocation(
                name=cname,
                normalized_name=f"country:{cc.lower()}",
                raw_text=text,
                location_type="country",
                country_code=cc,
                country_name=cname,
            )

        reg = _lookup_region(tok)
        if reg is not None:
            rname, cc, cname = reg
            return NormalizedLocation(
                name=rname,
                normalized_name=f"region:{_canonical_key(rname)}:{cc.lower()}",
                raw_text=text,
                location_type="region",
                country_code=cc,
                country_name=cname,
                admin_region=rname,
                parent_location=cname,
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                coordinate_confidence=coordinate_confidence,
            )

        low_tok = tok.lower()
        is_broad_phrase = any(kw in low_tok for kw in _BROAD_REGION_KEYWORDS)
        if is_broad_phrase:
            return NormalizedLocation(
                name=tok,
                normalized_name=f"region:{_canonical_key(tok)}",
                raw_text=text,
                location_type="region",
                admin_region=tok,
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                coordinate_confidence=coordinate_confidence,
            )

        return NormalizedLocation(
            name=tok,
            normalized_name=f"city:{_canonical_key(tok)}",
            raw_text=text,
            location_type="city",
            city=tok,
            latitude=latitude,
            longitude=longitude,
            coordinate_source=coordinate_source,
            coordinate_confidence=coordinate_confidence,
        )

    # 2. Multi-part comma-separated location (tail may be country or region)
    last_country = lookup_country(parts[-1])
    if last_country is not None:
        cc, cname = last_country
        body = parts[:-1]
    else:
        tail_reg = _lookup_region(parts[-1])
        if tail_reg is not None:
            rname, cc, cname = tail_reg
            if len(parts) == 2:
                # e.g. "Kyoto, Kansai" or "Paris, Texas" -> (city, region)
                city_name = parts[0]
                return NormalizedLocation(
                    name=city_name,
                    normalized_name=f"city:{_canonical_key(city_name)}:{_canonical_key(rname)}:{cc.lower()}",
                    raw_text=text,
                    location_type="city",
                    country_code=cc,
                    country_name=cname,
                    admin_region=rname,
                    city=city_name,
                    parent_location=f"{rname}, {cname}",
                    latitude=latitude,
                    longitude=longitude,
                    coordinate_source=coordinate_source,
                    coordinate_confidence=coordinate_confidence,
                )
        cc, cname = None, None
        body = parts

    if len(body) == 1:
        head = body[0]
        reg = _lookup_region(head, country_code=cc)
        if reg is not None:
            rname, reg_cc, reg_cname = reg
            eff_cc = cc or reg_cc
            eff_cname = cname or reg_cname
            return NormalizedLocation(
                name=rname,
                normalized_name=f"region:{_canonical_key(rname)}:{eff_cc.lower()}",
                raw_text=text,
                location_type="region",
                country_code=eff_cc,
                country_name=eff_cname,
                admin_region=rname,
                parent_location=eff_cname,
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                coordinate_confidence=coordinate_confidence,
            )
        low_head = head.lower()
        if any(kw in low_head for kw in _BROAD_REGION_KEYWORDS):
            norm_suffix = f":{cc.lower()}" if cc else ""
            return NormalizedLocation(
                name=head,
                normalized_name=f"region:{_canonical_key(head)}{norm_suffix}",
                raw_text=text,
                location_type="region",
                country_code=cc,
                country_name=cname,
                admin_region=head,
                parent_location=cname,
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                coordinate_confidence=coordinate_confidence,
            )
        norm_suffix = f":{cc.lower()}" if cc else ""
        return NormalizedLocation(
            name=head,
            normalized_name=f"city:{_canonical_key(head)}{norm_suffix}",
            raw_text=text,
            location_type="city",
            country_code=cc,
            country_name=cname,
            city=head,
            parent_location=cname,
            latitude=latitude,
            longitude=longitude,
            coordinate_source=coordinate_source,
            coordinate_confidence=coordinate_confidence,
        )

    # 2+ body parts before optional country: check if body[-1] is a region (City, Region, Country)
    # vs a city (Locality, City, Country)
    mid_reg = _lookup_region(body[-1], country_code=cc)
    if mid_reg is not None:
        rname, reg_cc, reg_cname = mid_reg
        eff_cc = cc or reg_cc
        eff_cname = cname or reg_cname
        city_name = body[-2]
        locality_name = ", ".join(body[:-2]) if len(body) > 2 else None
        if locality_name:
            return NormalizedLocation(
                name=locality_name,
                normalized_name=(
                    f"locality:{_canonical_key(locality_name)}:{_canonical_key(city_name)}"
                    f":{eff_cc.lower()}"
                ),
                raw_text=text,
                location_type="locality",
                country_code=eff_cc,
                country_name=eff_cname,
                admin_region=rname,
                city=city_name,
                locality=locality_name,
                parent_location=f"{city_name}, {rname}, {eff_cname}",
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                coordinate_confidence=coordinate_confidence,
            )
        return NormalizedLocation(
            name=city_name,
            normalized_name=(
                f"city:{_canonical_key(city_name)}:{_canonical_key(rname)}:{eff_cc.lower()}"
            ),
            raw_text=text,
            location_type="city",
            country_code=eff_cc,
            country_name=eff_cname,
            admin_region=rname,
            city=city_name,
            parent_location=f"{rname}, {eff_cname}",
            latitude=latitude,
            longitude=longitude,
            coordinate_source=coordinate_source,
            coordinate_confidence=coordinate_confidence,
        )

    # body = [locality, city] or [sub, city]
    locality_name = body[0]
    city_name = body[-1]
    norm_suffix = f":{cc.lower()}" if cc else ""
    parent = f"{city_name}, {cname}" if cname else city_name
    return NormalizedLocation(
        name=locality_name,
        normalized_name=(
            f"locality:{_canonical_key(locality_name)}:{_canonical_key(city_name)}{norm_suffix}"
        ),
        raw_text=text,
        location_type="locality",
        country_code=cc,
        country_name=cname,
        city=city_name,
        locality=locality_name,
        parent_location=parent,
        latitude=latitude,
        longitude=longitude,
        coordinate_source=coordinate_source,
        coordinate_confidence=coordinate_confidence,
    )


def split_multi_destinations(raw: str | None) -> list[NormalizedLocation]:
    """Parse single or multi-city destination strings while preserving exact sequence."""
    text = _clean_segment(raw or "")
    if not text:
        return []

    # Check if there is an explicit connector (&, and, ->, /, |)
    if _MULTI_DEST_SPLIT_RE.search(text):
        segments = [
            _clean_segment(s) for s in _MULTI_DEST_SPLIT_RE.split(text) if _clean_segment(s)
        ]
        # Also split leading comma-separated items before connector
        expanded: list[str] = []
        for idx, seg in enumerate(segments):
            if (
                idx < len(segments) - 1
                and "," in seg
                and lookup_country(seg.split(",")[-1]) is None
            ):
                expanded.extend(_clean_segment(p) for p in seg.split(",") if _clean_segment(p))
            else:
                expanded.append(seg)

        # Inherit trailing parent country/region onto preceding sibling cities when present
        # Example: "Tokyo, Kyoto & Osaka, Japan" -> all inherit Japan without mixing countries
        last_parsed = parse_destination_location(expanded[-1]) if expanded else None
        inherited_suffix = ""
        if last_parsed and last_parsed.location_type != "country" and last_parsed.country_name:
            if "," in expanded[-1]:
                inherited_suffix = last_parsed.country_name
                if last_parsed.admin_region:
                    inherited_suffix = f"{last_parsed.admin_region}, {last_parsed.country_name}"

        out: list[NormalizedLocation] = []
        seen_norm: set[str] = set()
        for idx, seg in enumerate(expanded):
            if idx < len(expanded) - 1 and inherited_suffix and "," not in seg:
                # Only attach inherited parent if segment itself is not a country
                if lookup_country(seg) is None:
                    seg = f"{seg}, {inherited_suffix}"
            loc = parse_destination_location(seg)
            if loc and loc.normalized_name not in seen_norm:
                seen_norm.add(loc.normalized_name)
                out.append(loc)
        return out

    # Guard comma-only multi-city inputs such as "Jaipur, Udaipur" or
    # "Tokyo, Kyoto, Osaka, Japan" without splitting "Shinjuku, Tokyo, Japan"
    # or "Paris, France".
    comma_parts = [_clean_segment(p) for p in text.split(",") if _clean_segment(p)]
    if len(comma_parts) >= 2:
        has_tail_country = lookup_country(comma_parts[-1]) is not None
        city_candidates = comma_parts[:-1] if has_tail_country else comma_parts
        if len(city_candidates) >= 2 and all(_is_known_city_token(p) for p in city_candidates):
            suffix = lookup_country(comma_parts[-1])[1] if has_tail_country else ""  # type: ignore[index]
            out: list[NormalizedLocation] = []
            seen_norm: set[str] = set()
            for part in city_candidates:
                seg = f"{part}, {suffix}" if suffix else part
                loc = parse_destination_location(seg)
                if loc and loc.normalized_name not in seen_norm:
                    seen_norm.add(loc.normalized_name)
                    out.append(loc)
            if len(out) >= 2:
                return out

    # Otherwise parse as a single hierarchical location
    single = parse_destination_location(text)
    return [single] if single else []


def normalize_entity_location(
    *,
    name: str,
    location_text: str | None = None,
    address: str | None = None,
    geographic_zone: str | None = None,
    parent_destination: NormalizedLocation | str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    coordinate_source: CoordinateSource = "unknown",
    coordinate_confidence: CoordinateConfidence = "unknown",
) -> NormalizedLocation:
    """Normalize a venue/attraction/restaurant/hotel retaining parent city/country cleanly."""
    parent_loc = (
        parse_destination_location(parent_destination)
        if isinstance(parent_destination, str)
        else parent_destination
    )

    lat, lon, c_src, c_conf = sanitize_coordinates(
        latitude,
        longitude,
        source=coordinate_source,
        confidence=coordinate_confidence,
    )

    loc_raw = _clean_segment(location_text or "") or _clean_segment(geographic_zone or "")
    parsed_loc = parse_destination_location(loc_raw) if loc_raw else None

    country_code = (parsed_loc.country_code if parsed_loc else None) or (
        parent_loc.country_code if parent_loc else None
    )
    country_name = (parsed_loc.country_name if parsed_loc else None) or (
        parent_loc.country_name if parent_loc else None
    )
    admin_region = (parsed_loc.admin_region if parsed_loc else None) or (
        parent_loc.admin_region if parent_loc else None
    )

    # Inherit city ONLY from a city/locality parent — NEVER promote a country/region name to city!
    parent_city = (
        parent_loc.city
        if parent_loc and parent_loc.location_type in ("city", "locality", "venue")
        else None
    )
    parsed_city = (
        parsed_loc.city if parsed_loc and parsed_loc.location_type in ("city", "locality") else None
    )
    # Demote parsed_loc.name to locality when location_text sits under a known parent_city.
    locality: str | None = None
    if parsed_loc and parent_city:
        if parsed_loc.location_type == "city" and _canonical_key(parsed_loc.name) != _canonical_key(
            parent_city
        ):
            locality = parsed_loc.name
            city = parent_city
        else:
            locality = parsed_loc.locality
            city = parsed_city or parent_city
    else:
        city = parsed_city or parent_city
        locality = parsed_loc.locality if parsed_loc else None

    if not locality and geographic_zone:
        gz = _clean_segment(geographic_zone)
        if (
            gz
            and (not city or _canonical_key(gz) != _canonical_key(city))
            and (not country_name or _canonical_key(gz) != _canonical_key(country_name))
        ):
            locality = gz

    parent_parts = [p for p in (locality, city, admin_region, country_name) if p]
    parent_str = ", ".join(dict.fromkeys(parent_parts)) or None
    venue_clean = _clean_segment(name)
    norm_key = _canonical_key(venue_clean)
    if city:
        norm_key = f"{norm_key}:{_canonical_key(city)}"
    if country_code:
        norm_key = f"{norm_key}:{country_code.lower()}"

    return NormalizedLocation(
        name=venue_clean or loc_raw or "Venue",
        normalized_name=f"venue:{norm_key}",
        raw_text=_clean_segment(address or "") or loc_raw or venue_clean,
        location_type="venue",
        country_code=country_code,
        country_name=country_name,
        admin_region=admin_region,
        city=city,
        locality=locality,
        parent_location=parent_str,
        latitude=lat,
        longitude=lon,
        coordinate_source=c_src,
        coordinate_confidence=c_conf,
    )


def extract_suggested_destinations(
    research_data: dict[str, Any] | None,
    *,
    parent_location: NormalizedLocation | None,
    limit: int = 8,
) -> list[NormalizedLocation]:
    """Extract read-only suggested sub-destinations (cities/regions) from research data."""
    if not isinstance(research_data, dict):
        return []

    parent_cc = parent_location.country_code if parent_location else None
    parent_cname = parent_location.country_name if parent_location else None
    parent_key = _canonical_key(parent_location.name) if parent_location else ""

    suggestions: list[NormalizedLocation] = []
    seen: set[str] = set()

    def _consider(raw: str | None) -> None:
        if not raw or len(suggestions) >= limit:
            return
        text = _clean_segment(raw)
        if not text:
            return
        # If single segment like "Kyoto" when parent is "Japan", append parent country
        cand_input = f"{text}, {parent_cname}" if ("," not in text and parent_cname) else text
        loc = parse_destination_location(cand_input)
        if loc is None:
            return
        if _canonical_key(loc.name) == parent_key:
            return
        if loc.location_type not in ("city", "region"):
            return
        if parent_cc and loc.country_code and loc.country_code != parent_cc:
            return
        if loc.normalized_name not in seen:
            seen.add(loc.normalized_name)
            suggestions.append(loc)

    for area in research_data.get("accommodation", {}).get("areas") or []:
        if isinstance(area, dict):
            _consider(area.get("name"))
    for dt_opt in research_data.get("day_trips") or []:
        if isinstance(dt_opt, dict):
            _consider(dt_opt.get("region") or dt_opt.get("name"))
    for att in research_data.get("attractions") or []:
        if isinstance(att, dict):
            raw_loc = att.get("location")
            if isinstance(raw_loc, str) and "," in raw_loc:
                # Pick city/region segment rather than street/neighbourhood when comma-separated
                parts = [_clean_segment(p) for p in raw_loc.split(",") if _clean_segment(p)]
                for p in reversed(parts):
                    if lookup_country(p) is None and _canonical_key(p) != parent_key:
                        _consider(p)
                        break

    return suggestions


def resolve_destination_scope(
    destination: str | None,
    *,
    confirmed_destinations: list[str] | None = None,
    scope_mode: DestinationScopeMode | None = None,
    research_data: dict[str, Any] | None = None,
) -> DestinationScopeAnalysis:
    """Analyze geographic precision and determine whether itinerary generation needs specificity."""
    primary_list = split_multi_destinations(destination)
    primary = primary_list[0] if primary_list else None

    confirmed: list[NormalizedLocation] = []
    seen: set[str] = set()
    raw_confirmed = [c for c in (confirmed_destinations or []) if _clean_segment(c)]
    for item in raw_confirmed:
        # Attach parent country only when unambiguous and item is single-token
        candidate = (
            f"{_clean_segment(item)}, {primary.country_name}"
            if (
                "," not in item
                and primary
                and primary.country_name
                and lookup_country(item) is None
            )
            else _clean_segment(item)
        )
        loc = parse_destination_location(candidate)
        if loc and loc.normalized_name not in seen:
            seen.add(loc.normalized_name)
            confirmed.append(loc)

    if not confirmed:
        confirmed = list(primary_list)

    effective_mode: DestinationScopeMode = scope_mode or "auto"
    is_broad = bool(primary and primary.location_type in ("country", "region"))
    has_city_precision = any(
        loc.location_type in ("city", "locality", "venue") for loc in confirmed
    )
    is_multi = len(confirmed) > 1 or bool(
        research_data and len(confirmed) == 0 and len(primary_list) > 1
    )
    allows_broad = effective_mode in ("country_wide", "multi_region")
    requires_spec = bool(confirmed) and (not has_city_precision) and (not allows_broad)

    suggested = (
        extract_suggested_destinations(research_data, parent_location=primary)
        if is_broad or requires_spec
        else []
    )

    msg: str | None = None
    if requires_spec and primary is not None:
        level_label = "country" if primary.location_type == "country" else "broad region"
        msg = (
            f"'{primary.display_label()}' is a {level_label}. Confirm one or more cities "
            "(for example via Trip Details or the city selector), or explicitly choose a "
            "multi-region/country-wide itinerary before generating a day-by-day schedule."
        )

    return DestinationScopeAnalysis(
        primary=primary,
        confirmed_locations=confirmed,
        suggested_locations=suggested,
        is_broad_destination=is_broad,
        is_multi_destination=is_multi,
        requires_specificity=requires_spec,
        allows_country_wide=allows_broad or is_broad,
        scope_mode=effective_mode,
        specificity_message=msg,
    )


def ordered_destination_names(
    destination: str | None,
    confirmed_destinations: list[str] | None = None,
) -> list[str]:
    """Return ordered, deduplicated individual destination names without dropping cities.

    - Single-city trips return a 1-element list (e.g. ``["New Delhi"]``).
    - Multi-city trips return each city in confirmed sequence (e.g. ``["Jaipur", "Udaipur"]``).
    - Broad countries/regions without confirmed cities return ``[destination]``.
    """
    scope = resolve_destination_scope(
        destination,
        confirmed_destinations=confirmed_destinations,
    )
    city_names = [
        loc.name
        for loc in scope.confirmed_locations
        if loc.location_type in ("city", "locality", "venue") and loc.name
    ]
    if city_names:
        return list(dict.fromkeys(city_names))
    if scope.primary and scope.primary.name:
        return [scope.primary.name]
    raw = _clean_segment(destination or "")
    return [raw] if raw else []


__all__ = [
    "CoordinateConfidence",
    "CoordinateSource",
    "DestinationScopeAnalysis",
    "DestinationScopeMode",
    "LocationType",
    "NormalizedLocation",
    "extract_suggested_destinations",
    "lookup_country",
    "normalize_entity_location",
    "ordered_destination_names",
    "parse_destination_location",
    "resolve_destination_scope",
    "sanitize_coordinates",
    "split_multi_destinations",
]
