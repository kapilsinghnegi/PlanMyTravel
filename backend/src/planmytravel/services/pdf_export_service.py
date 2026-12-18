"""Backend PDF itinerary and trip brief generation using fpdf2."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTFont
from fpdf import FPDF
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import TripNotFoundError
from planmytravel.models.itinerary import ItineraryStatus
from planmytravel.planning.booking import sanitize_external_url
from planmytravel.planning.budget import format_currency_amount
from planmytravel.repositories.bookings import TripBookingRepository
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.evidence import EvidenceCoverageStatus
from planmytravel.schemas.requirements import TravelDatePrecision, TravelDates, TripRequirements
from planmytravel.schemas.research import (
    BookingPriceStatus,
    BudgetFitStatus,
    DataConfidence,
    PriceScope,
)
from planmytravel.schemas.sharing import (
    SharedBudgetBreakdownItem,
    SharedHotelOption,
    SharedItinerary,
    SharedResearchBudgetSummary,
    SharedTripResponse,
)
from planmytravel.services.access import ensure_guest_session_active
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.trip_snapshot import assemble_trip_snapshot

_ACCENT_RGB = (15, 76, 92)  # Deep teal-navy
_ACCENT_LIGHT_RGB = (236, 244, 246)
_TEXT_RGB = (28, 34, 42)
_MUTED_RGB = (100, 110, 122)
_BORDER_RGB = (216, 222, 228)
_WARN_BG_RGB = (254, 246, 230)
_WARN_TEXT_RGB = (146, 86, 12)


@dataclass(frozen=True, slots=True)
class _FontBundle:
    family: str
    regular: Path | None
    bold: Path | None
    italic: Path | None
    fallbacks: tuple[Path, ...] = ()


def _discover_fonts() -> _FontBundle:
    bundled = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    candidates: list[tuple[str, Path, Path | None, Path | None]] = [
        (
            "PlanSans",
            bundled / "DejaVuSans.ttf",
            bundled / "DejaVuSans-Bold.ttf",
            None,
        ),
        (
            "PlanSans",
            Path(r"C:\Windows\Fonts\segoeui.ttf"),
            Path(r"C:\Windows\Fonts\segoeuib.ttf"),
            Path(r"C:\Windows\Fonts\segoeuii.ttf"),
        ),
        (
            "PlanSans",
            Path(r"C:\Windows\Fonts\arial.ttf"),
            Path(r"C:\Windows\Fonts\arialbd.ttf"),
            Path(r"C:\Windows\Fonts\ariali.ttf"),
        ),
        (
            "PlanSans",
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
        ),
        (
            "PlanSans",
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf"),
        ),
        (
            "PlanSans",
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf"),
        ),
    ]
    fallback_candidates = [
        Path(r"C:\Windows\Fonts\Nirmala.ttf"),
        Path(r"C:\Windows\Fonts\malgun.ttf"),
        Path(r"C:\Windows\Fonts\simsunb.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    ]
    fallbacks = tuple(p for p in fallback_candidates if p.exists() and p.suffix.lower() == ".ttf")

    for family, regular, bold, italic in candidates:
        if regular.exists():
            return _FontBundle(
                family=family,
                regular=regular,
                bold=bold if bold and bold.exists() else None,
                italic=italic if italic and italic.exists() else None,
                fallbacks=fallbacks,
            )
    return _FontBundle(family="helvetica", regular=None, bold=None, italic=None)


def _load_cmap(font_path: Path | None) -> set[int] | None:
    if font_path is None or not font_path.exists():
        return None
    try:
        tt = TTFont(str(font_path), fontNumber=0)
        cmap = tt.getBestCmap()
        tt.close()
        return set(cmap.keys()) if cmap else None
    except Exception:
        return None


def _sanitize_for_cmap(
    text: str,
    allowed_codepoints: set[int] | None,
    *,
    unicode_font: bool,
) -> str:
    cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text or "")
    if not unicode_font:
        return cleaned.encode("latin-1", "replace").decode("latin-1")
    if allowed_codepoints is None:
        return cleaned
    out: list[str] = []
    for ch in cleaned:
        code = ord(ch)
        if ch in ("\n", "\r", "\t") or code in allowed_codepoints:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _format_dates(travel_dates: TravelDates | None, duration_days: int | None) -> str:
    parts: list[str] = []
    if travel_dates is not None:
        if travel_dates.start_date and travel_dates.end_date:
            parts.append(
                f"{travel_dates.start_date.strftime('%b %d, %Y')} - "
                f"{travel_dates.end_date.strftime('%b %d, %Y')}"
            )
        elif travel_dates.start_date:
            parts.append(f"From {travel_dates.start_date.strftime('%b %d, %Y')}")
        elif travel_dates.description:
            parts.append(travel_dates.description)
        elif (
            travel_dates.precision == TravelDatePrecision.MONTH_YEAR
            and travel_dates.month
            and travel_dates.year
        ):
            parts.append(dt.date(travel_dates.year, travel_dates.month, 1).strftime("%B %Y"))
        elif travel_dates.precision == TravelDatePrecision.MONTH and travel_dates.month:
            parts.append(dt.date(2026, travel_dates.month, 1).strftime("%B"))
        elif travel_dates.precision == TravelDatePrecision.YEAR and travel_dates.year:
            parts.append(str(travel_dates.year))
        elif travel_dates.precision == TravelDatePrecision.FLEXIBLE:
            parts.append("Flexible dates")
    if duration_days:
        parts.append(f"{duration_days} day{'s' if duration_days != 1 else ''}")
    return " · ".join(parts) if parts else "Dates not specified"


def _format_scope_label(raw: str | PriceScope | None) -> str:
    if raw is None:
        return "Estimate"
    val = raw.value if isinstance(raw, PriceScope) else str(raw)
    mapping = {
        "fixed_total": "Trip total",
        "one_time": "One-time",
        "per_person": "Per person",
        "per_room_per_night": "Per room / night",
        "per_room_per_booking": "Per room / stay",
        "per_person_per_night": "Per person / night",
        "per_booking": "Per booking",
        "per_group": "Per group",
        "round_trip": "Round trip",
        "daily": "Daily",
        "unknown": "Estimate",
    }
    return mapping.get(val, val.replace("_", " ").capitalize())


def _format_verification_label(
    *,
    is_missing: bool = False,
    price_source: str | None = None,
    confidence: DataConfidence | None = None,
    price_status: BookingPriceStatus | None = None,
) -> str:
    if is_missing or price_status == BookingPriceStatus.UNAVAILABLE:
        return "Unverified"
    if price_source == "verified_source" or (
        price_status == BookingPriceStatus.VERIFIED_OFFER and confidence == DataConfidence.VERIFIED
    ):
        return "Verified"
    if price_status == BookingPriceStatus.VERIFIED_OFFER:
        return "Verified"
    if price_status == BookingPriceStatus.SOURCED_INDICATIVE:
        return "Sourced indicative"
    if confidence == DataConfidence.VERIFIED and price_status != BookingPriceStatus.ESTIMATED:
        return "Verified"
    if confidence == DataConfidence.OUTDATED_POSSIBLE:
        return "Outdated possible"
    return "Estimated"


def _format_money(amount: float | None, currency: str | None) -> str:
    if amount is None:
        return "Unavailable"
    return format_currency_amount(amount, currency or "USD")


def _format_money_range(
    low: float | None,
    high: float | None,
    currency: str | None,
) -> str:
    if low is None and high is None:
        return "Unavailable"
    if low is not None and high is not None and abs(high - low) > 0.5:
        return f"{_format_money(low, currency)} - {_format_money(high, currency)}"
    return _format_money(low if low is not None else high, currency)


def _format_citation_suffix(
    citation_numbers: list[int] | None,
    *,
    is_unverified: bool = False,
) -> str:
    unique: list[int] = []
    for num in citation_numbers or []:
        if isinstance(num, int) and num > 0 and num not in unique:
            unique.append(num)
    if unique:
        return " " + " ".join(f"[{n}]" for n in unique[:5])
    if is_unverified:
        return " [Unverified]"
    return ""


def _safe_filename(display_name: str, itinerary: SharedItinerary | None) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", display_name.lower()).strip("-")[:50] or "trip"
    if itinerary is not None:
        return f"planmytravel-{slug}-v{itinerary.version_number}.pdf"
    return f"planmytravel-{slug}.pdf"


class _TripPDF(FPDF):
    def __init__(self, *, trip_title: str, font_bundle: _FontBundle) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.trip_title = trip_title
        self.font_bundle = font_bundle
        self._unicode_font = font_bundle.regular is not None
        self._allowed_cps: set[int] | None = None

        if font_bundle.regular is not None:
            self.add_font(font_bundle.family, style="", fname=str(font_bundle.regular))
            if font_bundle.bold is not None:
                self.add_font(font_bundle.family, style="B", fname=str(font_bundle.bold))
            if font_bundle.italic is not None:
                self.add_font(font_bundle.family, style="I", fname=str(font_bundle.italic))

            allowed = _load_cmap(font_bundle.regular) or set()
            loaded_fallbacks: list[str] = []
            for idx, fb_path in enumerate(font_bundle.fallbacks):
                fb_name = f"PlanFallback{idx}"
                try:
                    self.add_font(fb_name, style="", fname=str(fb_path))
                    loaded_fallbacks.append(fb_name)
                    fb_cmap = _load_cmap(fb_path)
                    if fb_cmap:
                        allowed |= fb_cmap
                except Exception:
                    continue
            if loaded_fallbacks:
                self.set_fallback_fonts(loaded_fallbacks)
            self._allowed_cps = allowed if allowed else None

        self.set_margins(15, 16, 15)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()

    def txt(self, value: str | None) -> str:
        if not value:
            return ""
        return _sanitize_for_cmap(value, self._allowed_cps, unicode_font=self._unicode_font)

    def set_font_style(self, style: str = "", size: float = 10) -> None:
        if style == "B" and self._unicode_font and self.font_bundle.bold is None:
            style = ""
        if style == "I" and self._unicode_font and self.font_bundle.italic is None:
            style = ""
        self.set_font(self.font_bundle.family, style=style, size=size)

    def header(self) -> None:
        if self.page_no() <= 1:
            return
        self.set_y(8)
        self.set_font_style("B", 8.5)
        self.set_text_color(*_MUTED_RGB)
        self.cell(self.epw * 0.7, 5, self.txt(self.trip_title[:70]), align="L")
        self.set_font_style("", 8.5)
        self.cell(self.epw * 0.3, 5, "PlanMyTravel", align="R")
        self.ln(6)
        self.set_draw_color(*_BORDER_RGB)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(17)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_draw_color(*_BORDER_RGB)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(-10.5)
        self.set_font_style("", 8)
        self.set_text_color(*_MUTED_RGB)
        self.cell(self.epw * 0.65, 5, "Generated by PlanMyTravel · Travel Brief", align="L")
        self.cell(self.epw * 0.35, 5, f"Page {self.page_no()}/{{nb}}", align="R")

    def ensure_space(self, needed_mm: float) -> None:
        if self.get_y() + needed_mm > self.h - self.b_margin:
            self.add_page()

    def section_heading(self, title: str) -> None:
        self.ensure_space(22)
        self.ln(4)
        self.set_x(self.l_margin)
        self.set_font_style("B", 12.5)
        self.set_text_color(*_ACCENT_RGB)
        self.cell(self.epw, 7, self.txt(title))
        self.ln(7.5)
        self.set_draw_color(*_ACCENT_RGB)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)

    def kv_row(self, label: str, value: str) -> None:
        self.ensure_space(8)
        self.set_x(self.l_margin)
        label_w = 46.0
        self.set_font_style("B", 9.5)
        self.set_text_color(*_MUTED_RGB)
        self.cell(label_w, 5.5, self.txt(label))
        self.set_font_style("", 9.5)
        self.set_text_color(*_TEXT_RGB)
        self.set_x(self.l_margin + label_w)
        self.multi_cell(self.epw - label_w, 5.5, self.txt(value))

    def paragraph(self, text: str, *, size: float = 9.5, muted: bool = False) -> None:
        if not text.strip():
            return
        self.ensure_space(10)
        self.set_x(self.l_margin)
        self.set_font_style("", size)
        self.set_text_color(*(_MUTED_RGB if muted else _TEXT_RGB))
        self.multi_cell(self.epw, 5, self.txt(text))
        self.ln(1.5)


def _render_banner(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    ov = snapshot.overview
    it = snapshot.itinerary
    pdf.set_fill_color(*_ACCENT_RGB)
    banner_top = pdf.get_y()
    pdf.rect(pdf.l_margin, banner_top, pdf.epw, 26, style="F")

    pdf.set_xy(pdf.l_margin + 5, banner_top + 4)
    pdf.set_font_style("B", 9)
    pdf.set_text_color(210, 232, 236)
    pdf.cell(pdf.epw - 10, 4.5, "PLANMYTRAVEL · TRIP ITINERARY & BRIEF")

    pdf.set_xy(pdf.l_margin + 5, banner_top + 10)
    pdf.set_font_style("B", 16)
    pdf.set_text_color(255, 255, 255)
    title_text = it.title if it and it.title else ov.display_name
    pdf.cell(pdf.epw - 10, 7, pdf.txt(title_text[:68]))

    pdf.set_xy(pdf.l_margin + 5, banner_top + 18)
    pdf.set_font_style("", 9)
    pdf.set_text_color(225, 240, 243)
    subtitle_parts = [_format_dates(ov.travel_dates, ov.duration_days)]
    if it is not None:
        status_label = (
            "Finalized" if it.status == ItineraryStatus.FINALIZED else it.status.value.capitalize()
        )
        subtitle_parts.append(f"Itinerary v{it.version_number} ({status_label})")
    else:
        subtitle_parts.append("Trip Overview (Draft)")
    subtitle_parts.append(f"Exported {dt.datetime.now(dt.UTC).strftime('%b %d, %Y')}")
    pdf.cell(pdf.epw - 10, 5, pdf.txt("  |  ".join(subtitle_parts)))

    pdf.set_y(banner_top + 30)


def _render_overview(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    ov = snapshot.overview
    pdf.section_heading("1. Trip Overview")
    dest_label = ov.destination or "Not specified"
    if ov.confirmed_destinations:
        dest_label = ", ".join(ov.confirmed_destinations)
    elif ov.destination_hierarchy is not None:
        hierarchy = ov.destination_hierarchy
        readable = hierarchy.display_label()
        if readable:
            dest_label = (
                f"{readable} ({hierarchy.location_type.capitalize()})"
                if hierarchy.location_type in ("country", "region")
                else readable
            )
    pdf.kv_row("Destination", dest_label)
    if ov.confirmed_destinations:
        pdf.kv_row("Confirmed Cities / Areas", ", ".join(ov.confirmed_destinations))
    elif ov.destination_scope_mode == "country_wide":
        pdf.kv_row("Itinerary Scope", "Country-wide overview")
    if ov.departure_location:
        pdf.kv_row("Departure From", ov.departure_location)
    pdf.kv_row("Dates & Duration", _format_dates(ov.travel_dates, ov.duration_days))
    trav_parts = []
    if ov.travellers:
        trav_parts.append(f"{ov.travellers} traveller{'s' if ov.travellers != 1 else ''}")
    if ov.rooms:
        trav_parts.append(f"{ov.rooms} room{'s' if ov.rooms != 1 else ''}")
    if trav_parts:
        pdf.kv_row("Party", ", ".join(trav_parts))
    if ov.travel_style:
        pdf.kv_row("Travel Style", ov.travel_style)
    if ov.accommodation_preference:
        pdf.kv_row("Accommodation Pref.", ov.accommodation_preference)
    if ov.interests:
        pdf.kv_row("Interests", ", ".join(ov.interests))
    if ov.special_requirements:
        pdf.kv_row("Special Notes", ", ".join(ov.special_requirements))
    if snapshot.research_overview:
        pdf.ln(1.5)
        pdf.paragraph(snapshot.research_overview, size=9.5, muted=False)


def _render_breakdown_table(
    pdf: _TripPDF,
    items: list[SharedBudgetBreakdownItem],
    default_currency: str,
) -> None:
    if not items:
        return
    pdf.ensure_space(20)
    col_cat = pdf.epw * 0.31
    col_amt = pdf.epw * 0.31
    col_scope = pdf.epw * 0.20
    col_status = pdf.epw * 0.18

    pdf.set_x(pdf.l_margin)
    pdf.set_fill_color(*_ACCENT_LIGHT_RGB)
    pdf.set_font_style("B", 8.5)
    pdf.set_text_color(*_ACCENT_RGB)
    pdf.cell(col_cat, 6.5, "Category", border=1, fill=True)
    pdf.cell(col_amt, 6.5, "Amount", border=1, fill=True)
    pdf.cell(col_scope, 6.5, "Basis / Scope", border=1, fill=True)
    pdf.cell(col_status, 6.5, "Data Status", border=1, fill=True)
    pdf.ln(6.5)

    for item in items:
        pdf.ensure_space(8)
        cur = item.currency or default_currency
        if item.is_missing:
            amt_str = "Unverified"
        elif item.conversion_status == "unavailable" and item.original_amount is not None:
            orig = _format_money(item.original_amount, item.original_currency or cur)
            amt_str = f"{orig} (FX N/A)"
        elif item.amount_min is not None or item.amount_max is not None:
            amt_str = _format_money_range(
                item.amount_min if item.amount_min is not None else item.amount,
                item.amount_max if item.amount_max is not None else item.amount,
                cur,
            )
            if (
                item.original_amount is not None
                and item.original_currency
                and item.original_currency.upper() != cur.upper()
            ):
                orig = _format_money(item.original_amount, item.original_currency)
                amt_str = f"{amt_str} ({orig})"
        else:
            amt_str = _format_money(item.amount, cur)
            if (
                item.original_amount is not None
                and item.original_currency
                and item.original_currency.upper() != cur.upper()
            ):
                orig = _format_money(item.original_amount, item.original_currency)
                amt_str = f"{amt_str} ({orig})"
        status_str = _format_verification_label(
            is_missing=item.is_missing,
            price_source=item.price_source,
            confidence=item.confidence_status,
        )
        scope_str = _format_scope_label(item.pricing_basis or item.scope)

        pdf.set_x(pdf.l_margin)
        pdf.set_font_style("", 8.0)
        pdf.set_text_color(*_TEXT_RGB)
        cite_suf = _format_citation_suffix(item.citation_numbers)
        cat_txt = f"{item.category[: max(10, 28 - len(cite_suf))]}{cite_suf}"
        pdf.cell(col_cat, 6, pdf.txt(cat_txt), border=1)
        pdf.cell(col_amt, 6, pdf.txt(amt_str[:30]), border=1)
        pdf.cell(col_scope, 6, pdf.txt(scope_str[:20]), border=1)
        pdf.cell(col_status, 6, pdf.txt(status_str[:18]), border=1)
        pdf.ln(6)


def _format_budget_fit_label(
    *,
    fit_status: str | None,
    is_within_budget: bool | None,
) -> str:
    if fit_status == BudgetFitStatus.WITHIN_BUDGET.value or is_within_budget is True:
        return "Within target budget"
    if fit_status == BudgetFitStatus.ESTIMATED_WITHIN_BUDGET.value:
        return "Estimated within target budget (partial/indicative)"
    if fit_status == BudgetFitStatus.NEAR_BUDGET.value:
        return "Near target budget"
    if fit_status == BudgetFitStatus.OVER_BUDGET.value or is_within_budget is False:
        return "Exceeds target budget"
    if fit_status == BudgetFitStatus.CONVERSION_UNAVAILABLE.value:
        return "Incomplete: currency conversion unavailable"
    if fit_status == BudgetFitStatus.STALE_FX.value:
        return "Incomplete: stale exchange rate"
    if fit_status in (
        BudgetFitStatus.INCOMPLETE_ESTIMATE.value,
        BudgetFitStatus.INSUFFICIENT_EVIDENCE.value,
    ):
        return "Incomplete estimate (unverified items)"
    return "Comparison pending"


def _render_budget(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    pdf.section_heading("2. Budget Summary")
    it_budget = snapshot.itinerary.budget_analysis if snapshot.itinerary else None
    res_budget: SharedResearchBudgetSummary | None = snapshot.budget
    stated = snapshot.overview.stated_budget

    if it_budget is not None:
        cur = it_budget.currency or "USD"
        pdf.kv_row(
            "Estimated Trip Total",
            _format_money(it_budget.total_estimated_cost, cur)
            + f" ({it_budget.completeness_status.capitalize()} estimate)",
        )
        if it_budget.verified_subtotal is not None or it_budget.estimated_subtotal is not None:
            parts: list[str] = []
            if it_budget.verified_subtotal is not None and it_budget.verified_subtotal > 0:
                parts.append(f"Verified: {_format_money(it_budget.verified_subtotal, cur)}")
            if it_budget.estimated_subtotal is not None and it_budget.estimated_subtotal > 0:
                parts.append(f"Estimated: {_format_money(it_budget.estimated_subtotal, cur)}")
            if parts:
                pdf.kv_row("Verified vs Estimated", " · ".join(parts))
        if it_budget.per_person_estimate is not None:
            pdf.kv_row(
                "Per-Person Equivalent",
                f"{_format_money(it_budget.per_person_estimate, cur)} "
                f"({it_budget.travellers} traveller{'s' if it_budget.travellers != 1 else ''})",
            )
        if it_budget.budget_limit is not None:
            fit_note = _format_budget_fit_label(
                fit_status=it_budget.budget_fit_status,
                is_within_budget=it_budget.is_within_budget,
            )
            pdf.kv_row(
                "Target Total Budget",
                f"{_format_money(it_budget.budget_limit, cur)} ({fit_note})",
            )
        if it_budget.explanation:
            pdf.paragraph(it_budget.explanation, size=9, muted=True)
        _render_breakdown_table(pdf, it_budget.breakdown, cur)
        if it_budget.unconverted_categories:
            pdf.ln(1.5)
            pdf.paragraph(
                "Unconverted currencies (excluded from total): "
                + ", ".join(it_budget.unconverted_categories),
                size=8.5,
                muted=True,
            )
        if it_budget.has_stale_fx:
            pdf.paragraph(
                "Some reference exchange rates are older than 5 days and should be rechecked.",
                size=8.5,
                muted=True,
            )
        if it_budget.missing_categories:
            pdf.ln(1.5)
            pdf.paragraph(
                "Unpriced / unverified categories: " + ", ".join(it_budget.missing_categories),
                size=8.5,
                muted=True,
            )
        if it_budget.fx_disclaimer:
            pdf.paragraph(it_budget.fx_disclaimer, size=8, muted=True)
        if it_budget.assumptions:
            for assumption in it_budget.assumptions[:4]:
                pdf.paragraph(f"- {assumption}", size=8.5, muted=True)
        return

    if res_budget is not None:
        fallback_cur = res_budget.stated_budget.currency if res_budget.stated_budget else "USD"
        cur = res_budget.currency or fallback_cur
        pdf.kv_row(
            "Estimated Trip Total",
            _format_money(res_budget.total_estimate, cur)
            + f" ({res_budget.completeness_status.value.capitalize()})",
        )
        if res_budget.verified_subtotal is not None or res_budget.estimated_subtotal is not None:
            parts = []
            if res_budget.verified_subtotal is not None and res_budget.verified_subtotal > 0:
                parts.append(f"Verified: {_format_money(res_budget.verified_subtotal, cur)}")
            if res_budget.estimated_subtotal is not None and res_budget.estimated_subtotal > 0:
                parts.append(f"Estimated: {_format_money(res_budget.estimated_subtotal, cur)}")
            if parts:
                pdf.kv_row("Verified vs Estimated", " · ".join(parts))
        if res_budget.per_person_estimate is not None:
            pdf.kv_row("Per-Person Equivalent", _format_money(res_budget.per_person_estimate, cur))
        if res_budget.stated_budget is not None:
            fit_note = _format_budget_fit_label(
                fit_status=res_budget.budget_fit.value,
                is_within_budget=res_budget.within_budget,
            )
            stated_fmt = _format_money(
                res_budget.stated_budget.amount, res_budget.stated_budget.currency
            )
            pdf.kv_row(
                "Target Total Budget",
                f"{stated_fmt} ({fit_note})",
            )
        if res_budget.budget_fit_explanation:
            pdf.paragraph(res_budget.budget_fit_explanation, size=9, muted=True)
        _render_breakdown_table(pdf, res_budget.breakdown, cur)
        if res_budget.unconverted_categories:
            pdf.ln(1.5)
            pdf.paragraph(
                "Unconverted currencies (excluded from total): "
                + ", ".join(res_budget.unconverted_categories),
                size=8.5,
                muted=True,
            )
        if res_budget.has_stale_fx:
            pdf.paragraph(
                "Some reference exchange rates are older than 5 days and should be rechecked.",
                size=8.5,
                muted=True,
            )
        if res_budget.missing_categories:
            pdf.ln(1.5)
            pdf.paragraph(
                "Unpriced / unverified categories: " + ", ".join(res_budget.missing_categories),
                size=8.5,
                muted=True,
            )
        if res_budget.fx_disclaimer:
            pdf.paragraph(res_budget.fx_disclaimer, size=8, muted=True)
        for assumption in res_budget.assumptions[:4]:
            pdf.paragraph(f"- {assumption}", size=8.5, muted=True)
        return

    if stated and stated.amount is not None:
        is_pp = bool(stated.basis and stated.basis.value == "per_person")
        basis_txt = "per person" if is_pp else "total trip"
        pdf.kv_row(
            "Stated Budget",
            f"{_format_money(stated.amount, stated.currency)} ({basis_txt})",
        )
        pdf.paragraph(
            "Detailed category breakdown is not available until destination research completes.",
            size=9,
            muted=True,
        )
    else:
        pdf.paragraph(
            "No budget estimate or stated budget is available for this trip yet.",
            size=9,
            muted=True,
        )


def _render_accommodation(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    pdf.section_heading("3. Accommodation")
    acc = snapshot.accommodation
    if acc is None:
        pdf.paragraph(
            "Accommodation research is not available for this trip yet.",
            size=9,
            muted=True,
        )
        return

    if acc.overview:
        pdf.paragraph(acc.overview, size=9)
    if acc.tier_recommendation_reason:
        tier_label = (
            acc.recommended_tier.value.capitalize() if acc.recommended_tier else "Recommended"
        )
        pdf.paragraph(
            f"Recommended tier ({tier_label}): {acc.tier_recommendation_reason}",
            size=8.5,
            muted=True,
        )

    selected = [h for h in acc.hotels if h.is_selected]
    options: list[SharedHotelOption] = selected if selected else acc.hotels[:4]
    if not options:
        pdf.paragraph(
            "No specific properties were verified in retrieved sources.",
            size=9,
            muted=True,
        )
        return

    for hotel in options:
        pdf.ensure_space(24)
        pdf.set_x(pdf.l_margin)
        prefix = "[Selected] " if hotel.is_selected else ""
        tier_str = f" · {hotel.tier.value.capitalize()}" if hotel.tier else ""
        status_str = _format_verification_label(
            price_status=hotel.price_status,
            confidence=hotel.confidence_status,
        )
        pdf.set_font_style("B", 10)
        pdf.set_text_color(*_TEXT_RGB)
        hotel_cite = _format_citation_suffix(
            hotel.citation_numbers,
            is_unverified=not hotel.citation_numbers
            and hotel.price_status == BookingPriceStatus.UNAVAILABLE,
        )
        pdf.multi_cell(
            pdf.epw,
            5.5,
            pdf.txt(f"{prefix}{hotel.name}{tier_str} ({status_str}){hotel_cite}"),
        )

        meta_parts: list[str] = []
        if hotel.area:
            meta_parts.append(hotel.area)
        if hotel.address:
            meta_parts.append(hotel.address)
        if hotel.rating is not None:
            meta_parts.append(f"Rating {hotel.rating:.1f}/5")
        if meta_parts:
            pdf.paragraph(" · ".join(meta_parts), size=8.5, muted=True)

        stay_low = (
            hotel.total_stay_price_min
            if hotel.total_stay_price_min is not None
            else hotel.total_stay_price
        )
        stay_high = (
            hotel.total_stay_price_max
            if hotel.total_stay_price_max is not None
            else hotel.total_stay_price
        )
        stay_str = _format_money_range(stay_low, stay_high, hotel.currency)
        nightly_low = (
            hotel.price_range_min if hotel.price_range_min is not None else hotel.price_per_night
        )
        nightly_high = (
            hotel.price_range_max if hotel.price_range_max is not None else hotel.price_per_night
        )
        nightly_str = _format_money_range(nightly_low, nightly_high, hotel.currency)
        price_line = f"Stay total: {stay_str}"
        if nightly_str != "Unavailable":
            price_line += f"  |  Nightly: {nightly_str}"
        if hotel.nights:
            price_line += f" ({hotel.nights} night{'s' if hotel.nights != 1 else ''})"
        pdf.paragraph(price_line, size=9)

        first_link = hotel.booking_links[0] if hotel.booking_links else None
        booking_url = (first_link.url if first_link else None) or hotel.listing_url
        link_tag = (
            f" [{first_link.link_type.replace('_', ' ')}]"
            if first_link and first_link.link_type
            else ""
        )
        if booking_url:
            pdf.ensure_space(7)
            pdf.set_x(pdf.l_margin)
            pdf.set_font_style("", 8.5)
            pdf.set_text_color(*_ACCENT_RGB)
            pdf.cell(
                pdf.epw,
                5,
                pdf.txt(f"Booking link{link_tag}: {booking_url[:90]}"),
                link=booking_url,
            )
            pdf.ln(5.5)


def _render_itinerary(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    pdf.section_heading("4. Day-wise Itinerary")
    it = snapshot.itinerary
    if it is None or not it.days:
        pdf.paragraph(
            "No day-by-day itinerary has been generated for this trip yet.",
            size=9,
            muted=True,
        )
        return

    if it.description:
        pdf.paragraph(it.description, size=9, muted=True)

    for day in it.days:
        pdf.ensure_space(34)
        pdf.ln(2)
        pdf.set_x(pdf.l_margin)
        pdf.set_fill_color(*_ACCENT_LIGHT_RGB)
        pdf.set_font_style("B", 10.5)
        pdf.set_text_color(*_ACCENT_RGB)
        date_str = f" · {day.date.strftime('%a, %b %d, %Y')}" if day.date else ""
        day_header = f"Day {day.day_number}{date_str}: {day.title}"
        pdf.multi_cell(pdf.epw, 6.5, pdf.txt(day_header), fill=True)
        pdf.ln(1)

        if day.theme or day.geographic_zone or day.accommodation_anchor_name:
            anchor_label = (
                f"Stay: {day.accommodation_anchor_name}" if day.accommodation_anchor_name else None
            )
            sub = " · ".join(p for p in (day.theme, day.geographic_zone, anchor_label) if p)
            pdf.paragraph(sub, size=8.5, muted=True)
        if day.description:
            pdf.paragraph(day.description, size=9)

        if not day.activities:
            pdf.paragraph("No activities scheduled for this day.", size=8.5, muted=True)
        else:
            for act in day.activities:
                pdf.ensure_space(18)
                pdf.set_x(pdf.l_margin + 2)
                time_parts = []
                if act.start_time and act.end_time:
                    time_parts.append(f"{act.start_time}-{act.end_time}")
                elif act.start_time:
                    time_parts.append(act.start_time)
                elif act.duration_minutes:
                    time_parts.append(f"{act.duration_minutes} min")
                time_prefix = f"[{', '.join(time_parts)}] " if time_parts else ""
                type_label = act.activity_type.value.replace("_", " ").capitalize()

                pdf.set_font_style("B", 9.5)
                pdf.set_text_color(*_TEXT_RGB)
                is_act_unverified = not act.citation_numbers and any(
                    r.status == EvidenceCoverageStatus.UNVERIFIED for r in act.evidence_refs
                )
                act_cite = _format_citation_suffix(
                    act.citation_numbers, is_unverified=is_act_unverified
                )
                pdf.multi_cell(
                    pdf.epw - 2,
                    5,
                    pdf.txt(f"{time_prefix}{act.title} ({type_label}){act_cite}"),
                )

                loc_parts = [p for p in (act.location_name, act.location_address) if p]
                if loc_parts:
                    pdf.set_x(pdf.l_margin + 4)
                    pdf.set_font_style("", 8.5)
                    pdf.set_text_color(*_MUTED_RGB)
                    pdf.multi_cell(pdf.epw - 4, 4.5, pdf.txt("Location: " + " — ".join(loc_parts)))

                if act.order_index > 0 and (
                    act.travel_from_prev_duration_minutes is not None
                    or act.travel_from_prev_distance_km is not None
                ):
                    if act.travel_from_prev_distance_km is not None:
                        basis_label = (
                            "straight-line"
                            if act.travel_distance_basis == "straight_line"
                            else "approx. route"
                        )
                        transit_str = (
                            f"Transit from previous: ~{act.travel_from_prev_duration_minutes or 0} "
                            f"min ({act.travel_from_prev_distance_km:.1f} km, {basis_label})"
                        )
                    else:
                        transit_str = (
                            f"Transit from previous: ~{act.travel_from_prev_duration_minutes} min "
                            "(route distance unavailable without coordinates)"
                        )
                    pdf.set_x(pdf.l_margin + 4)
                    pdf.set_font_style("", 8.0)
                    pdf.set_text_color(*_MUTED_RGB)
                    pdf.multi_cell(pdf.epw - 4, 4.2, pdf.txt(transit_str))

                if act.description:
                    pdf.set_x(pdf.l_margin + 4)
                    pdf.set_font_style("", 8.5)
                    pdf.set_text_color(*_TEXT_RGB)
                    pdf.multi_cell(pdf.epw - 4, 4.5, pdf.txt(act.description))

                if act.cost_amount is not None and act.cost_amount > 0:
                    pdf.set_x(pdf.l_margin + 4)
                    pdf.set_font_style("", 8.5)
                    pdf.set_text_color(*_MUTED_RGB)
                    cost_str = _format_money(act.cost_amount, act.currency or it.currency)
                    pdf.cell(
                        pdf.epw - 4,
                        4.5,
                        pdf.txt(f"Estimated cost: {cost_str}"),
                    )
                    pdf.ln(4.5)
                pdf.ln(1)

        if day.notes:
            pdf.paragraph(f"Day note: {day.notes}", size=8.5, muted=True)


def _render_bookings(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    pdf.section_heading("5. Booking Readiness & External Links")
    readiness = snapshot.booking_readiness
    if readiness is None and not snapshot.bookings:
        pdf.paragraph(
            "No booking checklist items have been generated for this trip yet.",
            size=9,
            muted=True,
        )
        return

    if readiness is not None:
        pdf.kv_row("Checklist Status", readiness.status_label)
        pdf.kv_row(
            "Progress",
            f"{readiness.booked_count} of {readiness.required_count} required booking(s) "
            f"booked ({readiness.pending_count} pending, {readiness.skipped_count} skipped, "
            f"{readiness.not_required_count} not required)",
        )
        if readiness.outstanding_categories:
            cats = ", ".join(
                c.replace("_", " ").capitalize() for c in readiness.outstanding_categories
            )
            pdf.kv_row("Outstanding Actions", cats)
        pdf.paragraph(readiness.summary, size=9, muted=True)
        pdf.ln(1)

    for item in snapshot.bookings:
        pdf.ensure_space(18)
        cat_label = item.category.replace("_", " ").capitalize()
        status_label = item.booking_status.replace("_", " ").capitalize()
        pdf.set_x(pdf.l_margin)
        pdf.set_font_style("B", 9.5)
        pdf.set_text_color(*_TEXT_RGB)
        booking_cite = _format_citation_suffix(item.citation_numbers)
        pdf.multi_cell(
            pdf.epw,
            5,
            pdf.txt(f"[{cat_label}] {item.title} — {status_label}{booking_cite}"),
        )

        meta_parts: list[str] = []
        if item.travel_dates_label:
            meta_parts.append(item.travel_dates_label)
        if item.external_provider_name:
            meta_parts.append(f"Provider: {item.external_provider_name}")
        if item.price_amount is not None:
            money = _format_money(item.price_amount, item.currency)
            if (
                item.converted_amount is not None
                and item.display_currency
                and item.currency
                and item.currency.upper() != item.display_currency.upper()
            ):
                conv_money = _format_money(item.converted_amount, item.display_currency)
                money = f"~{conv_money} ({money})"
            unit = f" {item.price_unit}" if item.price_unit else ""
            meta_parts.append(f"{money}{unit} ({item.price_status.capitalize()})")
        if meta_parts:
            pdf.paragraph("  |  ".join(meta_parts), size=8.5, muted=True)

        link_url = item.external_booking_url or (
            item.alternative_links[0].url if item.alternative_links else None
        )
        link_type = (
            item.primary_link_type
            if item.primary_link_type and item.primary_link_type != "unavailable"
            else (item.alternative_links[0].link_type if item.alternative_links else "unavailable")
        )
        if link_url and link_type != "unavailable":
            type_tag = link_type.replace("_", " ").capitalize()
            pdf.ensure_space(6)
            pdf.set_x(pdf.l_margin + 2)
            pdf.set_font_style("", 8.5)
            pdf.set_text_color(*_ACCENT_RGB)
            pdf.cell(
                pdf.epw - 2,
                4.5,
                pdf.txt(f"External link [{type_tag}]: {link_url[:90]}"),
                link=link_url,
            )
            pdf.ln(5)
        else:
            pdf.paragraph("Booking link: Unavailable", size=8.5, muted=True)


def _render_notes_and_sources(pdf: _TripPDF, snapshot: SharedTripResponse) -> None:
    pdf.section_heading("6. Travel Notes & Practical Information")
    practical = snapshot.practical_info
    has_any_notes = False
    if practical is not None:
        fields = [
            ("Visa & Entry", practical.visa),
            ("Safety", practical.safety),
            ("Health", practical.health),
            ("Money & Payments", practical.money),
            ("Connectivity", practical.connectivity),
            ("Local Customs", practical.local_customs),
            ("Best Time to Visit", practical.best_time_to_visit),
            ("Packing", practical.packing),
        ]
        for label, value in fields:
            if value:
                has_any_notes = True
                pdf.kv_row(label, value)

    if snapshot.itinerary and snapshot.itinerary.warnings:
        has_any_notes = True
        pdf.ln(1.5)
        pdf.paragraph("Schedule advisories:", size=9, muted=False)
        for warn in snapshot.itinerary.warnings:
            pdf.paragraph(f"- {warn}", size=8.5, muted=True)

    if snapshot.research_notes:
        has_any_notes = True
        pdf.ln(1.5)
        for note in snapshot.research_notes:
            pdf.paragraph(f"- {note}", size=8.5, muted=True)

    if not has_any_notes:
        pdf.paragraph("No additional practical notes recorded yet.", size=9, muted=True)

    pdf.ln(2)
    pdf.ensure_space(14)
    pdf.set_x(pdf.l_margin)
    pdf.set_fill_color(*_WARN_BG_RGB)
    pdf.set_font_style("", 8.5)
    pdf.set_text_color(*_WARN_TEXT_RGB)
    pdf.multi_cell(pdf.epw, 4.8, pdf.txt(snapshot.pricing_disclaimer), fill=True)

    if snapshot.sources:
        pdf.section_heading("7. Research & Source Attribution")
        for idx, src in enumerate(snapshot.sources[:35], start=1):
            pdf.ensure_space(10)
            pdf.set_x(pdf.l_margin)
            pdf.set_font_style("", 8.5)
            pdf.set_text_color(*_TEXT_RGB)
            num = src.citation_number or idx
            src_origin = src.publisher or src.domain
            ver = src.verification.value.capitalize()
            pdf.multi_cell(
                pdf.epw,
                4.5,
                pdf.txt(f"[{num}] {src.title} ({src_origin} · {ver})"),
            )
            safe_url = sanitize_external_url(src.url)
            if safe_url:
                pdf.set_x(pdf.l_margin + 4)
                pdf.set_text_color(*_ACCENT_RGB)
                pdf.cell(pdf.epw - 4, 4.5, pdf.txt(safe_url[:100]), link=safe_url)
                pdf.ln(5)


def render_trip_pdf_bytes(snapshot: SharedTripResponse) -> bytes:
    """Render a persisted trip snapshot into a printable PDF document."""
    font_bundle = _discover_fonts()
    pdf = _TripPDF(trip_title=snapshot.overview.display_name, font_bundle=font_bundle)
    pdf.add_page()
    _render_banner(pdf, snapshot)
    _render_overview(pdf, snapshot)
    _render_budget(pdf, snapshot)
    _render_accommodation(pdf, snapshot)
    _render_itinerary(pdf, snapshot)
    _render_bookings(pdf, snapshot)
    _render_notes_and_sources(pdf, snapshot)
    raw = pdf.output()
    return bytes(raw)


class TripPdfExportService:
    """Assembles persisted trip data for an authorized owner and generates a PDF."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trips = TripRepository(session)
        self.itineraries = ItineraryRepository(session)
        self.research = ResearchResultRepository(session)
        self.bookings = TripBookingRepository(session)

    async def export_trip_pdf(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity,
        *,
        itinerary_id: uuid.UUID | None = None,
    ) -> tuple[bytes, str]:
        trip = await self.trips.get_for_identity(trip_id, identity)
        if trip is None:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        ensure_guest_session_active(trip, self.settings)

        try:
            req = TripRequirements.model_validate(trip.requirements or {})
        except Exception:
            req = TripRequirements()
        target_curr = req.budget.currency if req.budget else None
        booking_items = await self.bookings.list_for_trip(trip.id)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_curr,
            payloads=(trip.requirements,),
            destination=req.destination,
            extra_currencies=[b.currency for b in booking_items if b.currency],
        )

        snapshot = await assemble_trip_snapshot(
            trip=trip,
            itinerary_repo=self.itineraries,
            research_repo=self.research,
            booking_repo=self.bookings,
            itinerary_id=itinerary_id,
            prefer_finalized=False,
            fx_rates=fx_rates,
        )
        pdf_bytes = await asyncio.to_thread(render_trip_pdf_bytes, snapshot)
        filename = _safe_filename(snapshot.overview.display_name, snapshot.itinerary)
        return pdf_bytes, filename
