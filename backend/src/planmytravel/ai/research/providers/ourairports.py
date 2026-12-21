"""OurAirports airport identity and reference lookup service.

Uses the public-domain (CC0) OurAirports ``airports.csv`` dataset
(``https://ourairports.com/data/``) solely for airport identity, code
validation (IATA/ICAO/ident), coordinate lookup, and facility type filtering.

Explicit non-goals:
- Does NOT infer airline routes, operating carriers, schedules, fares, seat
  availability, or booking links.
- Does NOT treat ``scheduled_service`` or airport size as proof of an active
  commercial passenger route.
- Never blocks application startup or user requests if the dataset is absent or
  a refresh fails.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from planmytravel.ai.research.providers.reliability import (
    FreshnessState,
    ReliabilityState,
    evaluate_freshness,
)
from planmytravel.core.config import Settings
from planmytravel.planning.booking import sanitize_external_url
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import (
    _COUNTRY_ALIASES,
    parse_destination_location,
    sanitize_coordinates,
)

logger = logging.getLogger(__name__)

OURAIRPORTS_PROVIDER_ID = "ourairports"
OURAIRPORTS_DEFAULT_CSV_URL = "https://ourairports.com/data/airports.csv"
OURAIRPORTS_ATTRIBUTION = "OurAirports (Public Domain / CC0)"
OURAIRPORTS_LICENSE = "CC0 1.0 (Public Domain Dedication)"

PASSENGER_AIRPORT_TYPES: frozenset[str] = frozenset({"large_airport", "medium_airport"})
SMALL_AIRPORT_TYPE = "small_airport"
EXCLUDED_AIRPORT_TYPES: frozenset[str] = frozenset(
    {"closed", "heliport", "seaplane_base", "balloonport"}
)

_REQUIRED_CSV_COLUMNS: frozenset[str] = frozenset({"id", "ident", "type", "name"})
_MAX_CSV_ROWS = 200_000
_IATA_RE = re.compile(r"^[A-Z0-9]{3}$")
_ICAO_RE = re.compile(r"^[A-Z]{4}$")
_ISO_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_TYPE_RANK: dict[str, int] = {
    "large_airport": 0,
    "medium_airport": 1,
    "small_airport": 2,
}


def _fold_text(value: str | None) -> str:
    """Normalize whitespace, case, and Latin diacritics without claiming full transliteration."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = _NON_ALNUM_RE.sub(" ", stripped.lower()).strip()
    return " ".join(cleaned.split())


def _clean_str(raw: Any, *, max_len: int = 240) -> str | None:
    if raw is None:
        return None
    text = " ".join(str(raw).split()).strip()
    return text[:max_len] if text else None


def _parse_int(raw: Any) -> int | None:
    text = _clean_str(raw, max_len=32)
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _parse_float(raw: Any) -> float | None:
    text = _clean_str(raw, max_len=40)
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _parse_bool_flag(raw: Any) -> bool | None:
    text = (_clean_str(raw, max_len=16) or "").lower()
    if text in {"yes", "true", "1", "y"}:
        return True
    if text in {"no", "false", "0", "n"}:
        return False
    return None


def _normalize_iata(raw: Any) -> str | None:
    text = (_clean_str(raw, max_len=16) or "").upper()
    if _IATA_RE.match(text):
        return text
    return None


def _normalize_icao(raw_icao: Any) -> str | None:
    """Normalize an official ICAO identifier without promoting gps_code or ident."""
    candidate = _clean_str(raw_icao, max_len=16)
    if not candidate:
        return None
    upper = candidate.upper()
    if _ICAO_RE.match(upper):
        return upper
    return None


def _default_snapshot_path() -> Path:
    cache_root = os.environ.get("XDG_CACHE_HOME", "").strip()
    if cache_root:
        return Path(cache_root) / "planmytravel" / "ourairports_airports.csv"
    try:
        home = Path.home()
        if str(home) and home.exists():
            return home / ".cache" / "planmytravel" / "ourairports_airports.csv"
    except RuntimeError:
        pass
    return Path(tempfile.gettempdir()) / "planmytravel" / "ourairports_airports.csv"


def _resolve_country_code(country_hint: str | None) -> str | None:
    if not country_hint:
        return None
    cleaned = country_hint.strip()
    upper = cleaned.upper()
    if _ISO_COUNTRY_RE.match(upper):
        return upper
    alias = _COUNTRY_ALIASES.get(_fold_text(cleaned))
    return alias[0] if alias else None


class AirportRecord(BaseModel):
    """Normalized OurAirports facility record (identity and coordinates only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(min_length=1, max_length=40)
    ident: str = Field(min_length=1, max_length=24)
    icao_code: str | None = Field(default=None, max_length=8)
    gps_code: str | None = Field(default=None, max_length=16)
    iata_code: str | None = Field(default=None, max_length=8)
    local_code: str | None = Field(default=None, max_length=16)
    airport_type: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=240)
    municipality: str | None = Field(default=None, max_length=160)
    iso_country: str | None = Field(default=None, max_length=4)
    iso_region: str | None = Field(default=None, max_length=16)
    continent: str | None = Field(default=None, max_length=8)
    latitude: float | None = None
    longitude: float | None = None
    elevation_ft: int | None = None
    scheduled_service: bool | None = None
    home_link: str | None = Field(default=None, max_length=1000)
    wikipedia_link: str | None = Field(default=None, max_length=1000)
    is_closed: bool = False
    is_passenger_suitable: bool = False
    suitability_note: str | None = Field(default=None, max_length=160)


class OurAirportsSnapshotMetadata(BaseModel):
    """Provenance and dataset retrieval freshness (distinct from live service status)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider_id: str = OURAIRPORTS_PROVIDER_ID
    source_url: str = OURAIRPORTS_DEFAULT_CSV_URL
    retrieved_at: datetime | None = None
    source_last_modified: datetime | None = None
    snapshot_sha256: str | None = None
    record_count: int = Field(default=0, ge=0)
    freshness: FreshnessState = FreshnessState.UNKNOWN
    operational_status: Literal["reference_only"] = "reference_only"
    reliability: ReliabilityState = ReliabilityState.UNAVAILABLE
    attribution: str = OURAIRPORTS_ATTRIBUTION
    license: str = OURAIRPORTS_LICENSE


class AirportResolutionResult(BaseModel):
    """Conservative resolution result preserving ambiguity and exclusion reasons."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    status: Literal["resolved", "ambiguous", "unresolved", "unavailable"]
    match_type: Literal["iata", "icao", "gps", "ident", "city_or_name", "none"]
    selected: AirportRecord | None = None
    candidates: list[AirportRecord] = Field(default_factory=list)
    excluded_matches: list[AirportRecord] = Field(default_factory=list)
    metadata: OurAirportsSnapshotMetadata
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _OurAirportsIndex:
    records: tuple[AirportRecord, ...]
    by_iata: dict[str, tuple[AirportRecord, ...]]
    by_icao: dict[str, tuple[AirportRecord, ...]]
    by_gps: dict[str, tuple[AirportRecord, ...]]
    by_ident: dict[str, tuple[AirportRecord, ...]]
    by_municipality: dict[str, tuple[AirportRecord, ...]]
    by_name_fold: dict[str, tuple[AirportRecord, ...]]


def _build_index(records: list[AirportRecord]) -> _OurAirportsIndex:
    by_iata: dict[str, list[AirportRecord]] = {}
    by_icao: dict[str, list[AirportRecord]] = {}
    by_gps: dict[str, list[AirportRecord]] = {}
    by_ident: dict[str, list[AirportRecord]] = {}
    by_muni: dict[str, list[AirportRecord]] = {}
    by_name: dict[str, list[AirportRecord]] = {}

    for rec in records:
        if rec.iata_code:
            by_iata.setdefault(rec.iata_code, []).append(rec)
        if rec.icao_code:
            by_icao.setdefault(rec.icao_code, []).append(rec)
        if rec.gps_code:
            by_gps.setdefault(rec.gps_code, []).append(rec)
        by_ident.setdefault(rec.ident, []).append(rec)
        muni_key = _fold_text(rec.municipality)
        if muni_key:
            by_muni.setdefault(muni_key, []).append(rec)
        name_key = _fold_text(rec.name)
        if name_key:
            by_name.setdefault(name_key, []).append(rec)

    return _OurAirportsIndex(
        records=tuple(records),
        by_iata={k: tuple(v) for k, v in by_iata.items()},
        by_icao={k: tuple(v) for k, v in by_icao.items()},
        by_gps={k: tuple(v) for k, v in by_gps.items()},
        by_ident={k: tuple(v) for k, v in by_ident.items()},
        by_municipality={k: tuple(v) for k, v in by_muni.items()},
        by_name_fold={k: tuple(v) for k, v in by_name.items()},
    )


def parse_ourairports_csv(
    csv_text: str,
    *,
    max_rows: int = _MAX_CSV_ROWS,
) -> tuple[list[AirportRecord], str, int]:
    """Parse and validate OurAirports ``airports.csv`` synchronously.

    Raises ``ValueError`` if the CSV is empty, missing required headers, or yields
    zero valid airport records. Individual malformed rows are skipped safely.
    """
    if not csv_text or not csv_text.strip():
        raise ValueError("OurAirports CSV content is empty.")

    digest = hashlib.sha256(csv_text.encode("utf-8", errors="replace")).hexdigest()
    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames is None:
        raise ValueError("OurAirports CSV header row is missing.")

    normalized_headers = {str(h).strip() for h in reader.fieldnames if h is not None}
    missing = _REQUIRED_CSV_COLUMNS - normalized_headers
    if missing:
        raise ValueError(f"OurAirports CSV missing required columns: {', '.join(sorted(missing))}")

    records: list[AirportRecord] = []
    skipped = 0
    for idx, row in enumerate(reader):
        if idx >= max_rows:
            break
        if not isinstance(row, dict):
            skipped += 1
            continue
        ident = (_clean_str(row.get("ident"), max_len=24) or "").upper()
        raw_id = _clean_str(row.get("id"), max_len=40) or ident
        raw_type = (_clean_str(row.get("type"), max_len=40) or "").lower()
        name = _clean_str(row.get("name"), max_len=240)
        if not ident or not raw_id or not raw_type or not name:
            skipped += 1
            continue

        raw_lat = _parse_float(row.get("latitude_deg"))
        raw_lon = _parse_float(row.get("longitude_deg"))
        lat, lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)

        gps_code = (_clean_str(row.get("gps_code"), max_len=16) or "").upper() or None
        icao_code = _normalize_icao(row.get("icao_code"))
        iata_code = _normalize_iata(row.get("iata_code"))
        local_code = (_clean_str(row.get("local_code"), max_len=16) or "").upper() or None

        iso_country_raw = (_clean_str(row.get("iso_country"), max_len=8) or "").upper()
        iso_country = iso_country_raw if _ISO_COUNTRY_RE.match(iso_country_raw) else None
        iso_region = (_clean_str(row.get("iso_region"), max_len=16) or "").upper() or None
        continent = (_clean_str(row.get("continent"), max_len=8) or "").upper() or None
        municipality = _clean_str(row.get("municipality"), max_len=160)

        closed_col = _parse_bool_flag(row.get("closed"))
        is_closed = raw_type == "closed" or closed_col is True
        is_passenger_suitable = not is_closed and raw_type in PASSENGER_AIRPORT_TYPES
        if is_closed:
            suitability_note: str | None = "excluded: closed facility"
        elif raw_type in EXCLUDED_AIRPORT_TYPES:
            suitability_note = f"excluded: {raw_type}"
        elif raw_type == SMALL_AIRPORT_TYPE:
            suitability_note = "small_airport: limited commercial passenger relevance"
        else:
            suitability_note = None

        records.append(
            AirportRecord(
                record_id=raw_id,
                ident=ident,
                icao_code=icao_code,
                gps_code=gps_code,
                iata_code=iata_code,
                local_code=local_code,
                airport_type=raw_type,
                name=name,
                municipality=municipality,
                iso_country=iso_country,
                iso_region=iso_region,
                continent=continent,
                latitude=lat,
                longitude=lon,
                elevation_ft=_parse_int(row.get("elevation_ft")),
                scheduled_service=_parse_bool_flag(row.get("scheduled_service")),
                home_link=sanitize_external_url(_clean_str(row.get("home_link"), max_len=1000)),
                wikipedia_link=sanitize_external_url(
                    _clean_str(row.get("wikipedia_link"), max_len=1000)
                ),
                is_closed=is_closed,
                is_passenger_suitable=is_passenger_suitable,
                suitability_note=suitability_note,
            )
        )

    if not records:
        raise ValueError("OurAirports CSV contained zero valid airport records.")
    return records, digest, skipped


class OurAirportsReferenceService:
    """Thread/async-safe local snapshot manager and airport candidate resolver."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        snapshot_path: Path | str | None = None,
        csv_url: str | None = None,
        refresh_interval_seconds: int | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        auto_refresh: bool | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        cfg = settings
        self._enabled = cfg.ourairports_enabled if cfg is not None else True
        self._csv_url = (
            csv_url or (cfg.ourairports_csv_url if cfg is not None else OURAIRPORTS_DEFAULT_CSV_URL)
        ).strip()
        raw_path = (
            str(snapshot_path)
            if snapshot_path is not None
            else (cfg.ourairports_snapshot_path if cfg is not None else "")
        ).strip()
        self._snapshot_path: Path = Path(raw_path) if raw_path else _default_snapshot_path()
        self._meta_path: Path = self._snapshot_path.with_suffix(".meta.json")
        self._refresh_interval_seconds = (
            refresh_interval_seconds
            if refresh_interval_seconds is not None
            else (cfg.ourairports_refresh_interval_seconds if cfg is not None else 7 * 86_400)
        )
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else (cfg.ourairports_timeout_seconds if cfg is not None else 20.0)
        )
        self._max_retries = (
            max_retries
            if max_retries is not None
            else (cfg.ourairports_max_retries if cfg is not None else 2)
        )
        self._auto_refresh = (
            auto_refresh
            if auto_refresh is not None
            else (cfg.ourairports_auto_refresh if cfg is not None else True)
        )
        self._user_agent = (
            cfg.ourairports_user_agent
            if cfg is not None
            else "PlanMyTravel/0.1 (airport-reference)"
        )
        self._http_client = http_client
        self._index: _OurAirportsIndex | None = None
        self._metadata = OurAirportsSnapshotMetadata(source_url=self._csv_url)
        self._last_retrieved_utc: datetime | None = None
        self._load_lock = asyncio.Lock()
        self._refresh_lock = asyncio.Lock()

    @property
    def metadata(self) -> OurAirportsSnapshotMetadata:
        return self._metadata

    def is_available(self) -> bool:
        return self._enabled and self._index is not None and bool(self._index.records)

    def load_csv_text(
        self,
        csv_text: str,
        *,
        retrieved_at: datetime | None = None,
        source_last_modified: datetime | None = None,
        source_url: str | None = None,
    ) -> int:
        """Synchronously parse and atomically install a validated CSV snapshot."""
        records, digest, _skipped = parse_ourairports_csv(csv_text)
        index = _build_index(records)
        now = retrieved_at or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        max_age_days = max(1, int(self._refresh_interval_seconds // 86_400) or 7)
        freshness = evaluate_freshness(now, max_age_days=max_age_days, now=now)
        self._index = index
        self._metadata = OurAirportsSnapshotMetadata(
            source_url=source_url or self._csv_url,
            retrieved_at=now,
            source_last_modified=source_last_modified,
            snapshot_sha256=digest,
            record_count=len(records),
            freshness=freshness,
            operational_status="reference_only",
            reliability=ReliabilityState.ESTIMATED,
        )
        self._last_retrieved_utc = now
        return len(records)

    def _is_snapshot_stale(self, *, now: datetime | None = None) -> bool:
        if self._last_retrieved_utc is None:
            return True
        ref_now = now or datetime.now(UTC)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=UTC)
        age_seconds = (ref_now - self._last_retrieved_utc).total_seconds()
        return age_seconds >= self._refresh_interval_seconds

    @staticmethod
    def _atomic_write_text(target: Path, content: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_path, target)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _read_snapshot_sync(self) -> tuple[str, datetime, datetime | None] | None:
        if not self._snapshot_path.exists():
            return None
        stat = self._snapshot_path.stat()
        retrieved_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        source_last_modified: datetime | None = None
        if self._meta_path.exists():
            try:
                meta_payload = json.loads(self._meta_path.read_text(encoding="utf-8"))
                raw_ret = meta_payload.get("retrieved_at")
                if isinstance(raw_ret, str) and raw_ret:
                    parsed_ret = datetime.fromisoformat(raw_ret)
                    retrieved_at = (
                        parsed_ret.replace(tzinfo=UTC)
                        if parsed_ret.tzinfo is None
                        else parsed_ret.astimezone(UTC)
                    )
                raw_lm = meta_payload.get("source_last_modified")
                if isinstance(raw_lm, str) and raw_lm:
                    parsed_lm = datetime.fromisoformat(raw_lm)
                    source_last_modified = (
                        parsed_lm.replace(tzinfo=UTC)
                        if parsed_lm.tzinfo is None
                        else parsed_lm.astimezone(UTC)
                    )
            except (OSError, ValueError, TypeError):
                pass
        text = self._snapshot_path.read_text(encoding="utf-8", errors="replace")
        return text, retrieved_at, source_last_modified

    def _write_snapshot_sync(
        self,
        csv_text: str,
        *,
        retrieved_at: datetime,
        source_last_modified: datetime | None,
    ) -> None:
        self._atomic_write_text(self._snapshot_path, csv_text)
        meta_json = json.dumps(
            {
                "retrieved_at": retrieved_at.isoformat(),
                "source_last_modified": (
                    source_last_modified.isoformat() if source_last_modified is not None else None
                ),
            }
        )
        try:
            self._atomic_write_text(self._meta_path, meta_json)
        except OSError:
            pass

    async def ensure_loaded(self) -> bool:
        """Load local snapshot if present and refresh if absent or stale when enabled."""
        if not self._enabled:
            return False
        if self.is_available():
            if self._auto_refresh and self._is_snapshot_stale():
                await self.refresh(force=False)
            return self.is_available()

        async with self._load_lock:
            if not self.is_available():
                try:
                    loaded = await asyncio.to_thread(self._read_snapshot_sync)
                except OSError as exc:
                    logger.warning(
                        "Failed reading OurAirports snapshot %s: %s", self._snapshot_path, exc
                    )
                    loaded = None
                if loaded is not None:
                    text, retrieved_at, source_last_modified = loaded
                    try:
                        records, digest, _ = await asyncio.to_thread(parse_ourairports_csv, text)
                        index = await asyncio.to_thread(_build_index, records)
                        max_age_days = max(1, int(self._refresh_interval_seconds // 86_400) or 7)
                        self._index = index
                        self._metadata = OurAirportsSnapshotMetadata(
                            source_url=self._csv_url,
                            retrieved_at=retrieved_at,
                            source_last_modified=source_last_modified,
                            snapshot_sha256=digest,
                            record_count=len(records),
                            freshness=evaluate_freshness(retrieved_at, max_age_days=max_age_days),
                            operational_status="reference_only",
                            reliability=ReliabilityState.ESTIMATED,
                        )
                        self._last_retrieved_utc = retrieved_at
                    except ValueError as exc:
                        logger.warning("Ignoring invalid local OurAirports snapshot: %s", exc)

        if self._auto_refresh and (not self.is_available() or self._is_snapshot_stale()):
            await self.refresh(force=False)
        return self.is_available()

    async def _download_csv(self) -> tuple[str, datetime | None]:
        headers = {"User-Agent": self._user_agent, "Accept": "text/csv,*/*;q=0.8"}
        last_exc: Exception | None = None
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            try:
                if self._http_client is not None:
                    resp = await self._http_client.get(
                        self._csv_url,
                        headers=headers,
                        timeout=self._timeout_seconds,
                    )
                else:
                    async with httpx.AsyncClient(
                        timeout=self._timeout_seconds,
                        follow_redirects=True,
                    ) as client:
                        resp = await client.get(self._csv_url, headers=headers)
                resp.raise_for_status()
                last_mod: datetime | None = None
                raw_lm = resp.headers.get("last-modified")
                if raw_lm:
                    try:
                        parsed_lm = parsedate_to_datetime(raw_lm)
                        last_mod = (
                            parsed_lm.replace(tzinfo=UTC)
                            if parsed_lm.tzinfo is None
                            else parsed_lm.astimezone(UTC)
                        )
                    except (TypeError, ValueError):
                        last_mod = None
                return resp.text, last_mod
            except (httpx.HTTPError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    await asyncio.sleep(0.05 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    async def refresh(self, *, force: bool = False) -> bool:
        """Download and validate a fresh snapshot, preserving the last valid snapshot on error."""
        if not self._enabled:
            return False
        async with self._refresh_lock:
            if not force and self.is_available() and not self._is_snapshot_stale():
                return True
            try:
                csv_text, last_mod = await self._download_csv()
                records, digest, _ = await asyncio.to_thread(parse_ourairports_csv, csv_text)
                index = await asyncio.to_thread(_build_index, records)
            except (httpx.HTTPError, httpx.TimeoutException, ValueError) as exc:
                logger.warning("OurAirports refresh failed; preserving prior snapshot: %s", exc)
                return self.is_available()

            now = datetime.now(UTC)
            try:
                await asyncio.to_thread(
                    self._write_snapshot_sync,
                    csv_text,
                    retrieved_at=now,
                    source_last_modified=last_mod,
                )
            except OSError as exc:
                logger.warning("Failed persisting OurAirports snapshot to disk: %s", exc)

            max_age_days = max(1, int(self._refresh_interval_seconds // 86_400) or 7)
            self._index = index
            self._metadata = OurAirportsSnapshotMetadata(
                source_url=self._csv_url,
                retrieved_at=now,
                source_last_modified=last_mod,
                snapshot_sha256=digest,
                record_count=len(records),
                freshness=evaluate_freshness(now, max_age_days=max_age_days, now=now),
                operational_status="reference_only",
                reliability=ReliabilityState.ESTIMATED,
            )
            self._last_retrieved_utc = now
            return True

    def _current_metadata(self) -> OurAirportsSnapshotMetadata:
        if not self.is_available():
            return OurAirportsSnapshotMetadata(
                source_url=self._csv_url,
                freshness=FreshnessState.UNKNOWN,
                reliability=ReliabilityState.UNAVAILABLE,
            )
        max_age_days = max(1, int(self._refresh_interval_seconds // 86_400) or 7)
        freshness = evaluate_freshness(self._metadata.retrieved_at, max_age_days=max_age_days)
        return self._metadata.model_copy(update={"freshness": freshness})

    @staticmethod
    def _is_eligible(rec: AirportRecord, *, include_small: bool) -> bool:
        if rec.is_closed or rec.airport_type in EXCLUDED_AIRPORT_TYPES:
            return False
        if rec.airport_type in PASSENGER_AIRPORT_TYPES:
            return True
        return include_small and rec.airport_type == SMALL_AIRPORT_TYPE

    def resolve_code(
        self,
        code: str | None,
        *,
        include_small: bool = False,
    ) -> AirportResolutionResult:
        """Resolve an explicit IATA, ICAO, or OurAirports ident code conservatively."""
        meta = self._current_metadata()
        cleaned = (_clean_str(code, max_len=24) or "").upper()
        if not cleaned:
            return AirportResolutionResult(
                query="",
                status="unresolved",
                match_type="none",
                metadata=meta,
                warnings=["Empty airport code."],
            )
        if not self.is_available() or self._index is None:
            return AirportResolutionResult(
                query=cleaned,
                status="unavailable",
                match_type="none",
                metadata=meta,
                warnings=["OurAirports dataset is unavailable."],
            )

        matches: tuple[AirportRecord, ...] = ()
        match_type: Literal["iata", "icao", "gps", "ident", "none"] = "none"
        if _IATA_RE.match(cleaned) and cleaned in self._index.by_iata:
            matches = self._index.by_iata[cleaned]
            match_type = "iata"
        elif _ICAO_RE.match(cleaned) and cleaned in self._index.by_icao:
            matches = self._index.by_icao[cleaned]
            match_type = "icao"
        elif cleaned in self._index.by_gps:
            matches = self._index.by_gps[cleaned]
            match_type = "gps"
        elif cleaned in self._index.by_ident:
            matches = self._index.by_ident[cleaned]
            match_type = "ident"

        if not matches:
            return AirportResolutionResult(
                query=cleaned,
                status="unresolved",
                match_type="none",
                metadata=meta,
            )

        eligible = [r for r in matches if self._is_eligible(r, include_small=include_small)]
        excluded = [r for r in matches if r not in eligible]

        if len(eligible) == 1:
            return AirportResolutionResult(
                query=cleaned,
                status="resolved",
                match_type=match_type,
                selected=eligible[0],
                candidates=eligible,
                excluded_matches=excluded,
                metadata=meta,
            )
        if len(eligible) > 1:
            eligible.sort(key=lambda r: (_TYPE_RANK.get(r.airport_type, 9), r.name, r.ident))
            return AirportResolutionResult(
                query=cleaned,
                status="ambiguous",
                match_type=match_type,
                selected=None,
                candidates=eligible,
                excluded_matches=excluded,
                metadata=meta,
                warnings=[
                    f"Code '{cleaned}' matched multiple non-excluded airports; selection required."
                ],
            )
        return AirportResolutionResult(
            query=cleaned,
            status="unresolved",
            match_type=match_type,
            selected=None,
            candidates=[],
            excluded_matches=excluded,
            metadata=meta,
            warnings=[f"Code '{cleaned}' only matched excluded/closed/non-passenger facilities."],
        )

    def resolve_destination(
        self,
        query: str | None,
        *,
        country_hint: str | None = None,
        region_hint: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        include_small: bool = False,
        max_candidates: int = 8,
    ) -> AirportResolutionResult:
        """Resolve passenger airport candidates for a city, airport name, or code."""
        meta = self._current_metadata()
        raw_query = _clean_str(query, max_len=200) or ""
        if not raw_query:
            return AirportResolutionResult(
                query="",
                status="unresolved",
                match_type="none",
                metadata=meta,
                warnings=["Empty destination query."],
            )
        if not self.is_available() or self._index is None:
            return AirportResolutionResult(
                query=raw_query,
                status="unavailable",
                match_type="none",
                metadata=meta,
                warnings=["OurAirports dataset is unavailable."],
            )

        # Direct code match when caller passes an airport code (e.g., "DEL" or "RJTT")
        upper_q = raw_query.upper()
        if _IATA_RE.match(upper_q) or _ICAO_RE.match(upper_q):
            code_res = self.resolve_code(upper_q, include_small=include_small)
            if code_res.status != "unresolved" or code_res.excluded_matches:
                return code_res

        loc = parse_destination_location(raw_query)
        if loc is not None and loc.location_type == "country" and not country_hint:
            return AirportResolutionResult(
                query=raw_query,
                status="unresolved",
                match_type="none",
                metadata=meta,
                warnings=["Country-level destination requires a specific city or airport code."],
            )

        target_country = _resolve_country_code(country_hint) or (
            loc.country_code if loc and loc.country_code else None
        )
        target_region = (_clean_str(region_hint, max_len=16) or "").upper() or None
        search_text = (loc.city or loc.locality or loc.name) if loc is not None else raw_query
        folded_query = _fold_text(search_text)
        if not folded_query:
            return AirportResolutionResult(
                query=raw_query,
                status="unresolved",
                match_type="none",
                metadata=meta,
            )

        matched_pool: list[AirportRecord] = []
        seen_ids: set[str] = set()

        def _add_all(items: tuple[AirportRecord, ...] | list[AirportRecord]) -> None:
            for item in items:
                if item.record_id not in seen_ids:
                    seen_ids.add(item.record_id)
                    matched_pool.append(item)

        if folded_query in self._index.by_municipality:
            _add_all(self._index.by_municipality[folded_query])
        if folded_query in self._index.by_name_fold:
            _add_all(self._index.by_name_fold[folded_query])

        if not matched_pool:
            query_tokens = set(folded_query.split())
            for rec in self._index.records:
                muni_fold = _fold_text(rec.municipality)
                name_fold = _fold_text(rec.name)
                if muni_fold == folded_query or (
                    len(folded_query) >= 4
                    and (
                        folded_query in name_fold.split()
                        or query_tokens.issubset(set(name_fold.split()))
                    )
                ):
                    _add_all([rec])

        if target_country:
            matched_pool = [r for r in matched_pool if r.iso_country == target_country]
        if target_region:
            regional = [r for r in matched_pool if r.iso_region == target_region]
            if regional:
                matched_pool = regional

        eligible = [r for r in matched_pool if self._is_eligible(r, include_small=include_small)]
        excluded = [r for r in matched_pool if r not in eligible]

        if not eligible:
            return AirportResolutionResult(
                query=raw_query,
                status="unresolved",
                match_type="city_or_name" if excluded else "none",
                excluded_matches=excluded[:max_candidates],
                metadata=meta,
                warnings=(["Only closed or non-passenger facilities matched."] if excluded else []),
            )

        lat_c, lon_c, _, _ = sanitize_coordinates(latitude, longitude, reject_null_island=True)

        def _sort_key(rec: AirportRecord) -> tuple[int, float, int, str]:
            muni_exact = 0 if _fold_text(rec.municipality) == folded_query else 1
            type_r = _TYPE_RANK.get(rec.airport_type, 9)
            dist = 0.0
            if (
                lat_c is not None
                and lon_c is not None
                and rec.latitude is not None
                and rec.longitude is not None
            ):
                d = DistanceCalculator.haversine_distance(lat_c, lon_c, rec.latitude, rec.longitude)
                dist = d if d is not None else 1e9
            return (muni_exact, dist, type_r, rec.name)

        eligible.sort(key=_sort_key)
        distinct_countries = {r.iso_country for r in eligible if r.iso_country}

        if len(distinct_countries) > 1 and not target_country:
            return AirportResolutionResult(
                query=raw_query,
                status="ambiguous",
                match_type="city_or_name",
                selected=None,
                candidates=eligible[:max_candidates],
                excluded_matches=excluded[:max_candidates],
                metadata=meta,
                warnings=[
                    f"Destination '{raw_query}' matches airports across multiple countries "
                    f"({', '.join(sorted(distinct_countries))}); provide a country hint."
                ],
            )

        if len(eligible) == 1:
            return AirportResolutionResult(
                query=raw_query,
                status="resolved",
                match_type="city_or_name",
                selected=eligible[0],
                candidates=eligible,
                excluded_matches=excluded[:max_candidates],
                metadata=meta,
            )

        return AirportResolutionResult(
            query=raw_query,
            status="ambiguous",
            match_type="city_or_name",
            selected=None,
            candidates=eligible[:max_candidates],
            excluded_matches=excluded[:max_candidates],
            metadata=meta,
            warnings=[
                f"Multiple passenger airport candidates serve '{raw_query}'; "
                "explicit selection required."
            ],
        )


__all__ = [
    "EXCLUDED_AIRPORT_TYPES",
    "OURAIRPORTS_ATTRIBUTION",
    "OURAIRPORTS_DEFAULT_CSV_URL",
    "OURAIRPORTS_LICENSE",
    "OURAIRPORTS_PROVIDER_ID",
    "PASSENGER_AIRPORT_TYPES",
    "SMALL_AIRPORT_TYPE",
    "AirportRecord",
    "AirportResolutionResult",
    "OurAirportsReferenceService",
    "OurAirportsSnapshotMetadata",
    "parse_ourairports_csv",
]
