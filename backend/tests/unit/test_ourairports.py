from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from planmytravel.ai.research.booking.flights import normalize_and_enrich_flights
from planmytravel.ai.research.booking.transfers import normalize_and_enrich_transfers
from planmytravel.ai.research.providers.ourairports import (
    OURAIRPORTS_PROVIDER_ID,
    OurAirportsReferenceService,
    parse_ourairports_csv,
)
from planmytravel.ai.research.providers.reliability import FreshnessState, ReliabilityState
from planmytravel.core.config import Settings
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingPriceStatus,
    DataConfidence,
    ResearchSource,
    RouteSupportStatus,
    ScheduleStatus,
    SourceCategory,
    TransferOption,
    TransportRouteOption,
    VerificationStatus,
)

SAMPLE_CSV = "\n".join(
    [
        (
            "id,ident,type,name,latitude_deg,longitude_deg,elevation_ft,continent,"
            "iso_country,iso_region,municipality,scheduled_service,icao_code,iata_code,"
            "gps_code,local_code,home_link,wikipedia_link"
        ),
        (
            "1,VIDP,large_airport,Indira Gandhi International Airport,28.5665,77.1031,777,"
            "AS,IN,IN-DL,New Delhi,yes,VIDP,DEL,VIDP,,https://www.newdelhiairport.in/,"
            "https://en.wikipedia.org/wiki/Indira_Gandhi_International_Airport"
        ),
        (
            "2,VABB,large_airport,Chhatrapati Shivaji Maharaj International Airport,"
            "19.0887,72.8679,39,AS,IN,IN-MM,Mumbai,yes,VABB,BOM,VABB,,,"
        ),
        (
            "3,RJTT,large_airport,Tokyo Haneda International Airport,35.5523,139.7797,35,"
            "AS,JP,JP-13,Tokyo,yes,RJTT,HND,RJTT,,,"
        ),
        (
            "4,RJAA,large_airport,Narita International Airport,35.7647,140.3864,141,"
            "AS,JP,JP-12,Tokyo,yes,RJAA,NRT,RJAA,,,"
        ),
        (
            "5,LFPG,large_airport,Charles de Gaulle International Airport,49.0128,2.55,392,"
            "EU,FR,FR-IDF,Paris,yes,LFPG,CDG,LFPG,,,"
        ),
        (
            "6,KPRX,medium_airport,Cox Field,33.6365,-95.4514,547,"
            "NA,US,US-TX,Paris,no,KPRX,PRX,KPRX,,,"
        ),
        (
            "7,VILH,medium_airport,Kushok Bakula Rimpochee Airport,34.1359,77.5465,10682,"
            "AS,IN,IN-LA,Leh,yes,VILH,IXL,VILH,,,"
        ),
        "8,IN-0001,closed,Old Closed Strip,28.6000,77.2000,700,AS,IN,IN-DL,New Delhi,no,,CLS,,,,",
        (
            "9,IN-0002,heliport,Delhi Central Heliport,28.6100,77.2100,710,"
            "AS,IN,IN-DL,New Delhi,no,,HLP,,,,"
        ),
        (
            "10,JP-0001,seaplane_base,Tokyo Bay Seaplane Base,35.6200,139.7700,0,"
            "AS,JP,JP-13,Tokyo,no,,SPB,,,,"
        ),
        (
            "11,IN-0003,small_airport,Hindon Local Airstrip,28.7077,77.3610,700,"
            "AS,IN,IN-DL,Ghaziabad,no,VIDX,,VIDX,,,"
        ),
        (
            "12,XX01,medium_airport,Duplicate One Airport,10.0,20.0,100,"
            "EU,DE,DE-BE,DupCityA,yes,EDX1,DUP,EDX1,,,"
        ),
        (
            "13,XX02,medium_airport,Duplicate Two Airport,11.0,21.0,100,"
            "EU,AT,AT-9,DupCityB,yes,LOX2,DUP,LOX2,,,"
        ),
        (
            "14,SBGR,large_airport,São Paulo/Guarulhos International Airport,-23.4356,-46.4731,"
            "2461,SA,BR,BR-SP,São Paulo,yes,SBGR,GRU,SBGR,,,"
        ),
        (
            "15,LSZH,large_airport,Zürich Airport,47.4647,8.5492,1416,"
            "EU,CH,CH-ZH,Zürich,yes,LSZH,ZRH,LSZH,,,"
        ),
    ]
)


def _settings(tmp_path: Path, *, auto_refresh: bool = False) -> Settings:
    return Settings(
        ourairports_enabled=True,
        ourairports_snapshot_path=str(tmp_path / "airports.csv"),
        ourairports_auto_refresh=auto_refresh,
        ourairports_refresh_interval_seconds=86_400,
    )


def _req(origin: str | None = "New Delhi", destination: str = "Leh") -> TripRequirements:
    return TripRequirements(
        departure_location=origin,
        destination=destination,
        duration_days=4,
        travellers=1,
    )


def test_csv_parsing_valid_missing_optional_and_invalid_coords() -> None:
    minimal_csv = (
        "id,ident,type,name,latitude_deg,longitude_deg\n"
        "101,VOBL,large_airport,Kempegowda International Airport,13.1986,77.7066\n"
        "102,BAD1,medium_airport,Bad Coords Airport,999.0,0.0\n"
        "103,NULL0,medium_airport,Null Island Airport,0.0,0.0\n"
        "104,,small_airport,Missing Ident,,\n"
    )
    records, digest, skipped = parse_ourairports_csv(minimal_csv)
    assert digest
    assert skipped == 1
    assert len(records) == 3
    assert records[0].iata_code is None  # Never invented
    assert records[0].ident == "VOBL"
    assert records[0].icao_code is None
    assert records[0].latitude == pytest.approx(13.1986)
    assert records[1].latitude is None
    assert records[1].longitude is None
    assert records[2].latitude is None
    assert records[2].longitude is None


@pytest.mark.parametrize(
    "bad_csv",
    [
        "",
        "   \n  ",
        "id,ident,name\n1,VIDP,Only Three Required Columns\n",
        "id,ident,type,name\n,,,\n",
    ],
)
def test_csv_parsing_rejects_empty_or_missing_required_columns(bad_csv: str) -> None:
    with pytest.raises(ValueError):
        parse_ourairports_csv(bad_csv)


@pytest.mark.asyncio
async def test_refresh_handles_failures_preserves_snapshot_and_serializes_concurrent_calls(
    tmp_path: Path,
) -> None:
    calls = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return httpx.Response(
            200,
            text=SAMPLE_CSV,
            headers={"Last-Modified": "Mon, 14 Dec 2026 10:00:00 GMT"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    svc = OurAirportsReferenceService(
        _settings(tmp_path),
        http_client=client,
        max_retries=0,
    )
    try:
        r1, r2 = await asyncio.gather(svc.refresh(force=False), svc.refresh(force=False))
        assert r1 is True and r2 is True
        assert calls == 1  # Concurrent refresh serialized and second call reused fresh snapshot
        assert svc.is_available()
        assert svc.metadata.provider_id == OURAIRPORTS_PROVIDER_ID
        assert svc.metadata.operational_status == "reference_only"
        assert svc.metadata.freshness == FreshnessState.CURRENT
        assert svc.metadata.reliability == ReliabilityState.ESTIMATED
        assert svc.metadata.source_last_modified is not None
        prev_sha = svc.metadata.snapshot_sha256

        # ensure_loaded on a fresh instance reads disk snapshot without network call
        svc_disk = OurAirportsReferenceService(_settings(tmp_path), http_client=client)
        loaded = await svc_disk.ensure_loaded()
        assert loaded is True
        assert calls == 1
        assert svc_disk.metadata.snapshot_sha256 == prev_sha
    finally:
        await client.aclose()

    # Failing refresh (HTTP 500 + timeout) preserves last valid snapshot
    async def _fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    fail_client = httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))
    svc._http_client = fail_client
    try:
        ok = await svc.refresh(force=True)
        assert ok is True  # Prior valid snapshot preserved
        assert svc.metadata.snapshot_sha256 == prev_sha
    finally:
        await fail_client.aclose()


@pytest.mark.asyncio
async def test_startup_and_lookup_work_when_dataset_unavailable(tmp_path: Path) -> None:
    svc = OurAirportsReferenceService(_settings(tmp_path, auto_refresh=False))
    loaded = await svc.ensure_loaded()
    assert loaded is False
    assert not svc.is_available()
    res = svc.resolve_destination("New Delhi")
    assert res.status == "unavailable"
    assert res.selected is None
    assert res.metadata.reliability == ReliabilityState.UNAVAILABLE


def test_code_resolution_exact_duplicate_closed_heliport_and_missing(tmp_path: Path) -> None:
    svc = OurAirportsReferenceService(_settings(tmp_path))
    svc.load_csv_text(SAMPLE_CSV, retrieved_at=datetime.now(UTC))

    del_res = svc.resolve_code("  del ")
    assert del_res.status == "resolved"
    assert del_res.match_type == "iata"
    assert del_res.selected is not None
    assert del_res.selected.icao_code == "VIDP"

    hnd_res = svc.resolve_code("rjtt")
    assert hnd_res.status == "resolved"
    assert hnd_res.match_type == "icao"
    assert hnd_res.selected is not None
    assert hnd_res.selected.iata_code == "HND"

    unk = svc.resolve_code("ZZZ")
    assert unk.status == "unresolved"
    assert unk.selected is None

    empty = svc.resolve_code("   ")
    assert empty.status == "unresolved"

    dup = svc.resolve_code("DUP")
    assert dup.status == "ambiguous"
    assert dup.selected is None
    assert len(dup.candidates) == 2

    closed = svc.resolve_code("CLS")
    assert closed.status == "unresolved"
    assert closed.selected is None
    assert len(closed.excluded_matches) == 1
    assert closed.excluded_matches[0].is_closed is True

    heli = svc.resolve_code("HLP")
    assert heli.status == "unresolved"
    assert len(heli.excluded_matches) == 1
    assert heli.excluded_matches[0].airport_type == "heliport"


def test_candidate_selection_multi_airport_country_filtering_and_exclusions(
    tmp_path: Path,
) -> None:
    svc = OurAirportsReferenceService(_settings(tmp_path))
    svc.load_csv_text(SAMPLE_CSV, retrieved_at=datetime.now(UTC))

    # Multiple airports in Tokyo -> ambiguous, never arbitrary first row
    tokyo = svc.resolve_destination("Tokyo")
    assert tokyo.status == "ambiguous"
    assert tokyo.selected is None
    assert {c.iata_code for c in tokyo.candidates} == {"HND", "NRT"}
    assert any(e.airport_type == "seaplane_base" for e in tokyo.excluded_matches)

    # New Delhi excludes closed & heliport and resolves to VIDP
    delhi = svc.resolve_destination("New Delhi")
    assert delhi.status == "resolved"
    assert delhi.selected is not None
    assert delhi.selected.iata_code == "DEL"
    assert {e.airport_type for e in delhi.excluded_matches} == {"closed", "heliport"}

    # Paris without country hint matches FR + US -> ambiguous; with FR -> resolved CDG
    paris_any = svc.resolve_destination("Paris")
    assert paris_any.status == "ambiguous"
    assert paris_any.selected is None
    paris_fr = svc.resolve_destination("Paris", country_hint="France")
    assert paris_fr.status == "resolved"
    assert paris_fr.selected is not None
    assert paris_fr.selected.iata_code == "CDG"
    assert paris_fr.selected.scheduled_service is True

    # Paris, US has scheduled_service=False, still resolves when US hint given without inventing
    paris_us = svc.resolve_destination("Paris", country_hint="US")
    assert paris_us.status == "resolved"
    assert paris_us.selected is not None
    assert paris_us.selected.iata_code == "PRX"
    assert paris_us.selected.scheduled_service is False

    # Small airport excluded by default, included with note when include_small=True
    ghazi_default = svc.resolve_destination("Ghaziabad")
    assert ghazi_default.status == "unresolved"
    ghazi_small = svc.resolve_destination("Ghaziabad", include_small=True)
    assert ghazi_small.status == "resolved"
    assert ghazi_small.selected is not None
    assert ghazi_small.selected.iata_code is None  # Never fabricated
    assert "small_airport" in (ghazi_small.selected.suitability_note or "")

    # Country-level destination and unknown city remain unresolved
    country_only = svc.resolve_destination("Japan")
    assert country_only.status == "unresolved"
    unknown_city = svc.resolve_destination("Atlantis")
    assert unknown_city.status == "unresolved"

    # Diacritics normalized cleanly
    gru = svc.resolve_destination("Sao Paulo")
    assert gru.status == "resolved"
    assert gru.selected is not None
    assert gru.selected.iata_code == "GRU"

    zrh = svc.resolve_destination("Zurich")
    assert zrh.status == "resolved"
    assert zrh.selected is not None
    assert zrh.selected.iata_code == "ZRH"


def test_airport_reference_never_validates_routes_schedules_fares_or_invents_transfers(
    tmp_path: Path,
) -> None:
    svc = OurAirportsReferenceService(_settings(tmp_path))
    svc.load_csv_text(SAMPLE_CSV, retrieved_at=datetime.now(UTC))
    now = datetime.now(UTC)

    # Even with valid DEL and IXL codes in OurAirports, an uncorroborated flight route
    # remains UNVERIFIED with UNAVAILABLE schedule and price.
    src = ResearchSource(
        id="s1",
        title="Travel blog",
        url="https://example.com/leh-guide",
        domain="example.com",
        category=SourceCategory.GUIDE,
        verification=VerificationStatus.ESTIMATED,
        retrieved_at=now,
        section="flights",
    )
    flights, fl_status = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Leh",
                origin_code="CLS",  # Closed airport code must be rejected
                destination_code="IXL",
                departure_time="06:30",
                arrival_time="08:00",
                price_amount=6500.0,
                price_currency="INR",
                schedule_status=ScheduleStatus.VERIFIED,
                source_ids=["s1"],
            )
        ],
        requirements=_req("New Delhi", "Leh"),
        source_map={"s1": src},
        now=now,
        evidence=[{"url": src.url, "content": "Unrelated travel article."}],
        airport_reference=svc,
    )
    assert fl_status.option_count == 1
    fl = flights[0]
    assert fl.route_support_status == RouteSupportStatus.UNVERIFIED
    assert fl.schedule_status == ScheduleStatus.UNAVAILABLE
    assert fl.price_status == BookingPriceStatus.UNAVAILABLE
    assert fl.confidence_status == DataConfidence.UNKNOWN
    assert fl.origin_code is None

    # Even when a source snippet mentions a closed code ("CLS"), OurAirports rejects
    # the closed airport code while keeping valid IXL without upgrading schedule/fare.
    flights_with_closed_code, _ = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Leh",
                origin_code="CLS",
                destination_code="IXL",
                source_ids=["s1"],
            )
        ],
        requirements=_req("New Delhi", "Leh"),
        source_map={"s1": src},
        now=now,
        evidence=[
            {"url": src.url, "content": "Flights operate between New Delhi (CLS) and Leh (IXL)."}
        ],
        airport_reference=svc,
    )
    assert flights_with_closed_code[0].origin_code is None
    assert flights_with_closed_code[0].destination_code == "IXL"
    assert flights_with_closed_code[0].schedule_status == ScheduleStatus.UNAVAILABLE
    assert flights_with_closed_code[0].price_status == BookingPriceStatus.UNAVAILABLE

    # Airport transfer for unresolved destination does NOT fabricate "<dest> Airport"
    unknown_transfers, _ = normalize_and_enrich_transfers(
        [
            TransferOption(
                transfer_category="airport_transfer",
                name="Airport Taxi",
                description="Taxi from airport to town",
            )
        ],
        day_trips=[],
        requirements=_req("New Delhi", "Atlantis"),
        source_map={},
        now=now,
        airport_reference=svc,
    )
    assert unknown_transfers[0].route is None

    # Airport transfer for unambiguous Leh resolves real airport name & code
    leh_transfers, _ = normalize_and_enrich_transfers(
        [
            TransferOption(
                transfer_category="airport_transfer",
                name="Airport Taxi",
                description="Taxi from airport to Leh town",
            )
        ],
        day_trips=[],
        requirements=_req("New Delhi", "Leh"),
        source_map={},
        now=now,
        airport_reference=svc,
    )
    assert leh_transfers[0].route is not None
    assert "Kushok Bakula Rimpochee Airport (IXL)" in leh_transfers[0].route


@pytest.mark.asyncio
async def test_fresh_instance_auto_downloads_initial_snapshot_and_handles_failure(
    tmp_path: Path,
) -> None:
    # Default Settings enable auto-refresh so a fresh instance acquires initial dataset
    default_settings = Settings(ourairports_snapshot_path=str(tmp_path / "fresh.csv"))
    assert default_settings.ourairports_auto_refresh is True

    calls = 0

    async def _ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text=SAMPLE_CSV)

    client = httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler))
    svc = OurAirportsReferenceService(default_settings, http_client=client, max_retries=0)
    try:
        assert await svc.ensure_loaded() is True
        assert calls == 1
        assert svc.is_available()
        # Second call with fresh snapshot does not re-download
        assert await svc.ensure_loaded() is True
        assert calls == 1
    finally:
        await client.aclose()

    # Failed initial download leaves provider unavailable without raising
    async def _fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    fail_client = httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))
    svc_fail = OurAirportsReferenceService(
        Settings(ourairports_snapshot_path=str(tmp_path / "missing.csv")),
        http_client=fail_client,
        max_retries=0,
    )
    try:
        assert await svc_fail.ensure_loaded() is False
        assert not svc_fail.is_available()
    finally:
        await fail_client.aclose()


@pytest.mark.asyncio
async def test_stale_snapshot_across_restart_refreshes_and_preserves_age_on_failure(
    tmp_path: Path,
) -> None:
    snap_path = tmp_path / "airports.csv"
    stale_time = datetime.now(UTC) - timedelta(days=10)
    svc_seed = OurAirportsReferenceService(
        Settings(
            ourairports_snapshot_path=str(snap_path), ourairports_refresh_interval_seconds=86_400
        )
    )
    svc_seed._write_snapshot_sync(
        SAMPLE_CSV,
        retrieved_at=stale_time,
        source_last_modified=None,
    )

    # New instance simulates process restart: must NOT reset snapshot age to now
    # When refresh fails, stale snapshot remains usable with its original retrieved_at
    async def _bad_csv_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not,a,valid,csv\n")

    bad_client = httpx.AsyncClient(transport=httpx.MockTransport(_bad_csv_handler))
    svc_restart_fail = OurAirportsReferenceService(
        Settings(
            ourairports_snapshot_path=str(snap_path),
            ourairports_refresh_interval_seconds=86_400,
        ),
        http_client=bad_client,
        max_retries=0,
    )
    try:
        assert await svc_restart_fail.ensure_loaded() is True
        assert svc_restart_fail.metadata.retrieved_at == stale_time
        assert svc_restart_fail.metadata.freshness == FreshnessState.STALE
    finally:
        await bad_client.aclose()

    # When refresh succeeds, stale snapshot updates to fresh data
    refresh_calls = 0

    async def _good_handler(request: httpx.Request) -> httpx.Response:
        nonlocal refresh_calls
        refresh_calls += 1
        return httpx.Response(200, text=SAMPLE_CSV)

    good_client = httpx.AsyncClient(transport=httpx.MockTransport(_good_handler))
    svc_restart_ok = OurAirportsReferenceService(
        Settings(
            ourairports_snapshot_path=str(snap_path),
            ourairports_refresh_interval_seconds=86_400,
        ),
        http_client=good_client,
        max_retries=0,
    )
    try:
        assert await svc_restart_ok.ensure_loaded() is True
        assert refresh_calls == 1
        assert svc_restart_ok.metadata.freshness == FreshnessState.CURRENT
        assert svc_restart_ok.metadata.retrieved_at is not None
        assert svc_restart_ok.metadata.retrieved_at > stale_time
    finally:
        await good_client.aclose()


@pytest.mark.asyncio
async def test_disk_persistence_failure_retains_valid_in_memory_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=SAMPLE_CSV)

    client = httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler))
    svc = OurAirportsReferenceService(
        Settings(ourairports_snapshot_path=str(tmp_path / "ro.csv")),
        http_client=client,
        max_retries=0,
    )

    def _boom(*args: object, **kwargs: object) -> None:
        raise OSError("read-only filesystem")

    monkeypatch.setattr(svc, "_write_snapshot_sync", _boom)
    try:
        assert await svc.refresh(force=True) is True
        assert svc.is_available()
        assert svc.resolve_code("DEL").status == "resolved"
    finally:
        await client.aclose()


def test_conservative_airport_code_validation_and_identifier_correctness(
    tmp_path: Path,
) -> None:
    svc = OurAirportsReferenceService(_settings(tmp_path))
    csv_with_local = (
        SAMPLE_CSV
        + "\n"
        + (
            "16,ABCD,medium_airport,Local Ident Strip,12.34,56.78,100,"
            "AS,IN,IN-KA,LocalTown,no,,,,,,\n"
            "17,IN-0004,small_airport,GPS Strip,12.35,56.79,100,"
            "AS,IN,IN-KA,GpsTown,no,,,KGPS,,,\n"
        )
    )
    svc.load_csv_text(csv_with_local, retrieved_at=datetime.now(UTC))
    now = datetime.now(UTC)

    # 1. Official ICAO vs GPS code vs 4-char local ident
    del_rec = svc.resolve_code("VIDP").selected
    assert del_rec is not None and del_rec.icao_code == "VIDP"

    gps_res = svc.resolve_code("KGPS", include_small=True)
    assert gps_res.status == "resolved"
    assert gps_res.match_type == "gps"
    assert gps_res.selected is not None
    assert gps_res.selected.gps_code == "KGPS"
    assert gps_res.selected.icao_code is None

    local_res = svc.resolve_code("ABCD")
    assert local_res.status == "resolved"
    assert local_res.match_type == "ident"
    assert local_res.selected is not None
    assert local_res.selected.icao_code is None

    src = ResearchSource(
        id="s1",
        title="Airlines Guide",
        url="https://example.com/flights",
        domain="example.com",
        category=SourceCategory.TRANSPORT,
        verification=VerificationStatus.ESTIMATED,
        retrieved_at=now,
        section="flights",
    )

    # 2. Unknown code ("QXZ") & small airport ("VIDX") & ambiguous ("DUP") are preserved;
    #    independently supported route stays SUPPORTED even when airport is unknown.
    flights_preserved, _ = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Leh",
                origin_code="QXZ",
                destination_code="VIDX",
                source_ids=["s1"],
            ),
            TransportRouteOption(
                mode="Flight",
                departure_location="DupCityA",
                arrival_location="Leh",
                origin_code="DUP",
                destination_code=None,
                source_ids=["s1"],
            ),
        ],
        requirements=_req("New Delhi", "Leh"),
        source_map={"s1": src},
        now=now,
        evidence=[
            {
                "url": src.url,
                "content": (
                    "Flights from New Delhi (QXZ) and DupCityA (DUP) to Leh (VIDX) operate."
                ),
            }
        ],
        airport_reference=svc,
    )
    assert flights_preserved[0].route_support_status == RouteSupportStatus.SUPPORTED
    assert flights_preserved[0].origin_code == "QXZ"
    assert flights_preserved[0].destination_code == "VIDX"
    assert flights_preserved[1].origin_code == "DUP"
    # Supported route with unambiguous destination populates missing destination_code
    assert flights_preserved[1].destination_code == "IXL"

    # 3. Unavailable dataset preserves existing codes without clearing
    unavailable_svc = OurAirportsReferenceService(_settings(tmp_path, auto_refresh=False))
    flights_unavail, _ = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Leh",
                origin_code="QXZ",
                destination_code="CLS",
                source_ids=["s1"],
            )
        ],
        requirements=_req("New Delhi", "Leh"),
        source_map={"s1": src},
        now=now,
        evidence=[{"url": src.url, "content": "Flights from New Delhi (QXZ) to Leh (CLS)."}],
        airport_reference=unavailable_svc,
    )
    assert flights_unavail[0].origin_code == "QXZ"
    assert flights_unavail[0].destination_code == "CLS"

    # 4. Unsupported route cannot obtain newly resolved airport codes
    flights_unsupported, _ = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Leh",
                source_ids=["s1"],
            )
        ],
        requirements=_req("New Delhi", "Leh"),
        source_map={"s1": src},
        now=now,
        evidence=[{"url": src.url, "content": "Unrelated hotel blog."}],
        airport_reference=svc,
    )
    assert flights_unsupported[0].route_support_status == RouteSupportStatus.UNVERIFIED
    assert flights_unsupported[0].origin_code is None
    assert flights_unsupported[0].destination_code is None
