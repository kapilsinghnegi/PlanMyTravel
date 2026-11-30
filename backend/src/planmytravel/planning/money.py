"""Deterministic monetary parsing, canonical money representation, and pure FX math."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

FX_INDICATIVE_DISCLAIMER = (
    "Reference exchange rates are indicative only—not actual card, bank, or provider checkout "
    "rates. Converted estimates are not verified booking prices."
)

FX_STALE_MAX_AGE_DAYS = 5

SUPPORTED_CURRENCIES: frozenset[str] = frozenset(
    {
        "INR",
        "JPY",
        "USD",
        "EUR",
        "GBP",
        "CAD",
        "AUD",
        "SGD",
        "THB",
        "VND",
        "IDR",
        "KRW",
        "CNY",
        "CHF",
        "AED",
        "MYR",
        "NZD",
        "HKD",
        "TWD",
        "PHP",
        "TRY",
    }
)

_DOLLAR_CURRENCIES: frozenset[str] = frozenset(
    {"USD", "CAD", "AUD", "SGD", "NZD", "HKD", "TWD"}
)

_SYMBOL_PREFIX_MAP: dict[str, str] = {
    "₹": "INR",
    "rs.": "INR",
    "rs": "INR",
    "inr": "INR",
    "rupee": "INR",
    "rupees": "INR",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "₩": "KRW",
    "krw": "KRW",
    "won": "KRW",
    "₫": "VND",
    "vnd": "VND",
    "฿": "THB",
    "thb": "THB",
    "baht": "THB",
    "jpy": "JPY",
    "jp¥": "JPY",
    "yen": "JPY",
    "円": "JPY",
    "cny": "CNY",
    "cn¥": "CNY",
    "rmb": "CNY",
    "yuan": "CNY",
    "元": "CNY",
    "us$": "USD",
    "u.s.$": "USD",
    "usd": "USD",
    "s$": "SGD",
    "sg$": "SGD",
    "sgd": "SGD",
    "a$": "AUD",
    "au$": "AUD",
    "aud": "AUD",
    "c$": "CAD",
    "ca$": "CAD",
    "cad": "CAD",
    "hk$": "HKD",
    "hkd": "HKD",
    "nz$": "NZD",
    "nzd": "NZD",
    "nt$": "TWD",
    "twd": "TWD",
    "idr": "IDR",
    "rp": "IDR",
    "chf": "CHF",
    "aed": "AED",
    "myr": "MYR",
    "rm": "MYR",
    "php": "PHP",
    "₱": "PHP",
    "try": "TRY",
    "₺": "TRY",
}

_JAPAN_CONTEXT_RE = re.compile(
    r"\b(?:japan|tokyo|kyoto|osaka|nikko|hakone|maihama|yokohama|sapporo|"
    r"shinjuku|asakusa|shibuya|ginza|akihabara|ueno|nara|hiroshima|fukuoka|"
    r"kansai|narita|haneda|shinkansen|tokaido|disneysea|disneyland)\b",
    re.IGNORECASE,
)
_CHINA_CONTEXT_RE = re.compile(
    r"\b(?:china|beijing|shanghai|guangzhou|shenzhen|chengdu|hangzhou|xi'?an|"
    r"chongqing|suzhou|guilin|rmb|yuan)\b",
    re.IGNORECASE,
)
_USD_CONTEXT_RE = re.compile(
    r"\b(?:u\.?s\.?a?\.?|united\s+states|american\s+dollar|us\s+dollar|usd|"
    r"new\s+york|los\s+angeles|san\s+francisco|chicago|miami|hawaii|california|"
    r"florida|texas|las\s+vegas|orlando|seattle|boston)\b",
    re.IGNORECASE,
)
_CAD_CONTEXT_RE = re.compile(
    r"\b(?:canada|canadian|toronto|vancouver|montreal|banff|calgary|quebec)\b",
    re.IGNORECASE,
)
_AUD_CONTEXT_RE = re.compile(
    r"\b(?:australia|australian|sydney|melbourne|brisbane|perth|cairns)\b",
    re.IGNORECASE,
)
_SGD_CONTEXT_RE = re.compile(r"\b(?:singapore|singaporean)\b", re.IGNORECASE)

_FREE_RE = re.compile(
    r"\b(?:free(?:\s+entry|\s+admission)?|no\s+(?:admission|entry\s+fee|major\s+entry\s+fee)|"
    r"complimentary)\b",
    re.IGNORECASE,
)
_NOT_FREE_RE = re.compile(r"\bnot\s+free\b", re.IGNORECASE)

_CURRENCY_TOKEN = (
    r"(?:US\$|U\.S\.\$|SG?\$|AU?\$|CA?\$|HK\$|NZ\$|NT\$|JP¥|CN¥|"
    r"₹|€|£|¥|₩|₫|฿|₱|₺|\$|"
    r"(?:INR|JPY|USD|EUR|GBP|CAD|AUD|SGD|THB|VND|IDR|KRW|CNY|CHF|AED|MYR|NZD|HKD|TWD|PHP|TRY|RMB|"
    r"Rs\.?|yen|rupees?|euros?|baht|won|yuan|RM)(?![a-zA-Z]))"
)
_NUM_WITH_MULT = (
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<mult>k|thousand|lakh|lac|m|million|cr|crore)?(?![a-zA-Z0-9])"
)

# Range with prefix currency or suffix currency (or both):
# e.g. "JPY 7,900 - 9,000", "INR 1.5k - 2k", "7,000 - 9,000 JPY", "USD 120 to USD 180"
_PREFIX_RANGE_RE = re.compile(
    rf"(?P<c1>{_CURRENCY_TOKEN})\s*(?P<n1>\d[\d,]*(?:\.\d+)?)\s*"
    rf"(?P<m1>k|lakh|lac|m|million|cr|crore)?\s*"
    rf"(?:-|\u2013|\u2014|\bto\b)\s*"
    rf"(?:(?P<c2>{_CURRENCY_TOKEN})\s*)?(?P<n2>\d[\d,]*(?:\.\d+)?)\s*"
    rf"(?P<m2>k|lakh|lac|m|million|cr|crore)?",
    re.IGNORECASE,
)
_SUFFIX_RANGE_RE = re.compile(
    rf"(?<![a-zA-Z0-9.])(?P<n1>\d[\d,]*(?:\.\d+)?)\s*"
    rf"(?P<m1>k|lakh|lac|m|million|cr|crore)?\s*"
    rf"(?:-|\u2013|\u2014|\bto\b)\s*"
    rf"(?P<n2>\d[\d,]*(?:\.\d+)?)\s*(?P<m2>k|lakh|lac|m|million|cr|crore)?\s*"
    rf"(?P<c2>{_CURRENCY_TOKEN})",
    re.IGNORECASE,
)
_PREFIX_SINGLE_RE = re.compile(
    rf"(?P<c>{_CURRENCY_TOKEN})\s*{_NUM_WITH_MULT}",
    re.IGNORECASE,
)
_SUFFIX_SINGLE_RE = re.compile(
    rf"(?<![a-zA-Z0-9.]){_NUM_WITH_MULT}\s*(?P<c>{_CURRENCY_TOKEN})",
    re.IGNORECASE,
)


def _multiplier_factor(unit: str | None) -> Decimal:
    if not unit:
        return Decimal("1")
    low = unit.lower()
    if low in ("k", "thousand"):
        return Decimal("1000")
    if low in ("lakh", "lac"):
        return Decimal("100000")
    if low in ("m", "million"):
        return Decimal("1000000")
    if low in ("cr", "crore"):
        return Decimal("10000000")
    return Decimal("1")


def _parse_decimal(num_str: str, unit: str | None) -> Decimal | None:
    try:
        base = Decimal(num_str.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if base <= 0:
        return None
    val = base * _multiplier_factor(unit)
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _resolve_currency_token(
    raw_token: str | None,
    *,
    full_text: str,
    context_text: str = "",
    context_currency: str | None = None,
) -> tuple[str | None, bool]:
    """Resolve a matched currency token to ISO 4217 code, or mark ambiguous."""
    if not raw_token:
        return None, False
    token = raw_token.strip().lower()
    if token in _SYMBOL_PREFIX_MAP:
        return _SYMBOL_PREFIX_MAP[token], False

    combined_ctx = f"{full_text} {context_text}".strip()
    ctx_curr = context_currency.upper() if context_currency else None

    if token == "¥":
        if re.search(r"\b(?:jpy|yen)\b|円|jp¥", combined_ctx, re.IGNORECASE):
            return "JPY", False
        if re.search(r"\b(?:cny|rmb|yuan)\b|元|cn¥", combined_ctx, re.IGNORECASE):
            return "CNY", False
        if ctx_curr in ("JPY", "CNY"):
            return ctx_curr, False
        if _JAPAN_CONTEXT_RE.search(combined_ctx):
            return "JPY", False
        if _CHINA_CONTEXT_RE.search(combined_ctx):
            return "CNY", False
        return None, True

    if token == "$":
        # Check explicit ISO dollar codes in the same text or context first
        explicit_dollar = re.search(
            r"\b(USD|CAD|AUD|SGD|NZD|HKD|TWD)\b",
            full_text,
            re.IGNORECASE,
        )
        if explicit_dollar:
            return explicit_dollar.group(1).upper(), False
        if ctx_curr in _DOLLAR_CURRENCIES:
            return ctx_curr, False
        if _USD_CONTEXT_RE.search(combined_ctx):
            return "USD", False
        if _CAD_CONTEXT_RE.search(combined_ctx):
            return "CAD", False
        if _AUD_CONTEXT_RE.search(combined_ctx):
            return "AUD", False
        if _SGD_CONTEXT_RE.search(combined_ctx):
            return "SGD", False
        return None, True

    return None, False


def normalize_currency_code(raw: str | None) -> str | None:
    """Validate and normalize an explicit 3-letter supported currency code."""
    if not raw:
        return None
    cleaned = raw.strip().upper()
    if cleaned in SUPPORTED_CURRENCIES:
        return cleaned
    return None


@dataclass(frozen=True)
class ParsedMoneyResult:
    """Result of deterministic currency-anchored monetary parsing."""

    amount: Decimal | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    currency: str | None = None
    scope: str | None = None
    is_starting_price: bool = False
    is_free: bool = False
    is_ambiguous: bool = False

    @property
    def amount_float(self) -> float | None:
        return float(self.amount) if self.amount is not None else None


def infer_price_scope(text: str | None, default_scope: str = "one_time") -> str:
    """Infer scope from text cues while respecting unambiguous defaults."""
    low = (text or "").lower()
    if not low:
        return default_scope
    if "per room" in low and ("night" in low or "/night" in low or "per night" in low):
        return "per_room_per_night"
    if ("per person" in low or "per adult" in low or "/person" in low or "pp" in low) and (
        "night" in low
    ):
        return "per_person_per_night"
    if "per room" in low:
        return "per_room_per_booking"
    if "per person" in low or "per adult" in low or "per guest" in low or "/person" in low:
        return "per_person"
    if "per night" in low or "/night" in low or "nightly" in low:
        return "per_room_per_night" if "room" in default_scope else "daily"
    if "round trip" in low or "round-trip" in low or "return fare" in low:
        return "round_trip"
    if "per day" in low or "/day" in low or "daily" in low:
        return "daily"
    if "per group" in low or "per vehicle" in low or "per car" in low:
        return "per_group"
    if "total" in low or "full stay" in low:
        return "fixed_total"
    return default_scope


def parse_monetary_text(
    text: str | None,
    *,
    context_text: str = "",
    context_currency: str | None = None,
    default_scope: str = "one_time",
) -> ParsedMoneyResult:
    """Extract currency-anchored monetary values/ranges without matching bare integers.

    Never turns durations ('1 hour', '1-Day', '1 night', 'Tier 1') into currency amounts,
    and never substitutes ``context_currency`` when the text has no identifiable currency.
    """
    raw = (text or "").strip()
    if not raw:
        return ParsedMoneyResult(scope=default_scope)

    inferred_scope = infer_price_scope(raw, default_scope=default_scope)
    low = raw.lower()
    is_starting = any(k in low for k in ("from ", "starting", "onwards", "approx", "~", "+"))

    # Range check: prefix-currency range first ("JPY 7,900-9,000", "USD 100 - 150")
    m_pr = _PREFIX_RANGE_RE.search(raw)
    if m_pr:
        c1, amb1 = _resolve_currency_token(
            m_pr.group("c1"),
            full_text=raw,
            context_text=context_text,
            context_currency=context_currency,
        )
        c2, amb2 = _resolve_currency_token(
            m_pr.group("c2") or m_pr.group("c1"),
            full_text=raw,
            context_text=context_text,
            context_currency=context_currency,
        )
        if amb1 or amb2:
            return ParsedMoneyResult(
                scope=inferred_scope,
                is_starting_price=is_starting,
                is_ambiguous=True,
            )
        curr = c1 or c2
        v1 = _parse_decimal(m_pr.group("n1"), m_pr.group("m1"))
        v2 = _parse_decimal(m_pr.group("n2"), m_pr.group("m2"))
        if curr and v1 is not None and v2 is not None and (not c2 or c1 == c2):
            lo, hi = min(v1, v2), max(v1, v2)
            if lo > 0 and hi <= lo * Decimal("10"):
                mid = ((lo + hi) / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                return ParsedMoneyResult(
                    amount=mid,
                    amount_min=lo,
                    amount_max=hi,
                    currency=curr,
                    scope=inferred_scope,
                    is_starting_price=is_starting,
                )

    # Suffix-currency range ("7,900-9,000 JPY", "1.5k - 2k THB")
    m_sr = _SUFFIX_RANGE_RE.search(raw)
    if m_sr:
        curr, amb = _resolve_currency_token(
            m_sr.group("c2"),
            full_text=raw,
            context_text=context_text,
            context_currency=context_currency,
        )
        if amb:
            return ParsedMoneyResult(
                scope=inferred_scope,
                is_starting_price=is_starting,
                is_ambiguous=True,
            )
        v1 = _parse_decimal(m_sr.group("n1"), m_sr.group("m1"))
        v2 = _parse_decimal(m_sr.group("n2"), m_sr.group("m2"))
        if curr and v1 is not None and v2 is not None:
            lo, hi = min(v1, v2), max(v1, v2)
            if lo > 0 and hi <= lo * Decimal("10"):
                mid = ((lo + hi) / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                return ParsedMoneyResult(
                    amount=mid,
                    amount_min=lo,
                    amount_max=hi,
                    currency=curr,
                    scope=inferred_scope,
                    is_starting_price=is_starting,
                )

    # Single prefix or suffix currency match
    saw_ambiguous = False
    for pattern in (_PREFIX_SINGLE_RE, _SUFFIX_SINGLE_RE):
        for match in pattern.finditer(raw):
            curr, amb = _resolve_currency_token(
                match.group("c"),
                full_text=raw,
                context_text=context_text,
                context_currency=context_currency,
            )
            if amb:
                saw_ambiguous = True
                continue
            val = _parse_decimal(match.group("num"), match.group("mult"))
            if curr and val is not None:
                return ParsedMoneyResult(
                    amount=val,
                    amount_min=val,
                    amount_max=val,
                    currency=curr,
                    scope=inferred_scope,
                    is_starting_price=is_starting,
                )

    if saw_ambiguous:
        return ParsedMoneyResult(
            scope=inferred_scope,
            is_starting_price=is_starting,
            is_ambiguous=True,
        )

    if _FREE_RE.search(raw) and not _NOT_FREE_RE.search(raw):
        return ParsedMoneyResult(
            amount=Decimal("0.00"),
            amount_min=Decimal("0.00"),
            amount_max=Decimal("0.00"),
            currency=normalize_currency_code(context_currency),
            scope=inferred_scope,
            is_free=True,
        )

    return ParsedMoneyResult(scope=inferred_scope, is_starting_price=is_starting)


def resolve_explicit_or_parsed_money(
    *,
    explicit_amount: float | Decimal | None,
    explicit_currency: str | None,
    note: str | None,
    context_text: str = "",
    context_currency: str | None = None,
    default_scope: str = "one_time",
) -> ParsedMoneyResult:
    """Resolve structured monetary amounts cleanly; fallback strictly requires currency anchors."""
    norm_curr = normalize_currency_code(explicit_currency)
    if explicit_amount is not None:
        try:
            amt = Decimal(str(explicit_amount))
        except (InvalidOperation, ValueError):
            amt = None
        if amt is not None and amt >= 0:
            if amt == 0:
                return ParsedMoneyResult(
                    amount=Decimal("0.00"),
                    amount_min=Decimal("0.00"),
                    amount_max=Decimal("0.00"),
                    currency=norm_curr or normalize_currency_code(context_currency),
                    scope=default_scope,
                    is_free=True,
                )
            if norm_curr is not None:
                quant = amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                return ParsedMoneyResult(
                    amount=quant,
                    amount_min=quant,
                    amount_max=quant,
                    currency=norm_curr,
                    scope=default_scope,
                )

    parsed = parse_monetary_text(
        note,
        context_text=context_text,
        context_currency=context_currency,
        default_scope=default_scope,
    )
    if parsed.amount is not None:
        return parsed

    # If explicit_amount lacked currency, accept ONLY if parsed note gave unambiguous currency
    if explicit_amount is not None and parsed.currency and parsed.amount is None:
        try:
            amt = Decimal(str(explicit_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if amt > 0:
                return ParsedMoneyResult(
                    amount=amt,
                    amount_min=amt,
                    amount_max=amt,
                    currency=parsed.currency,
                    scope=default_scope,
                )
        except (InvalidOperation, ValueError):
            pass

    return parsed


@dataclass(frozen=True)
class FXRate:
    """Exchange rate record converting 1 unit of base_currency -> rate units of quote_currency."""

    base_currency: str
    quote_currency: str
    rate: Decimal
    rate_date: dt.date
    provider: str
    retrieved_at: dt.datetime
    is_stale: bool = False


class FXRateTable:
    """Pure in-memory rate lookup supporting direct, inverse, and pivot conversions."""

    def __init__(self, rates: list[FXRate] | tuple[FXRate, ...] = ()) -> None:
        self._direct: dict[tuple[str, str], FXRate] = {}
        for rate in rates:
            if rate.rate <= 0:
                continue
            key = (rate.base_currency.upper(), rate.quote_currency.upper())
            self._direct[key] = rate

    def __bool__(self) -> bool:
        return bool(self._direct)

    def currencies(self) -> set[str]:
        out: set[str] = set()
        for base, quote in self._direct:
            out.add(base)
            out.add(quote)
        return out

    def get_rate(self, base_currency: str, quote_currency: str) -> FXRate | None:
        base = base_currency.upper().strip()
        quote = quote_currency.upper().strip()
        if not base or not quote:
            return None
        if base == quote:
            today = dt.datetime.now(dt.UTC).date()
            return FXRate(
                base_currency=base,
                quote_currency=quote,
                rate=Decimal("1"),
                rate_date=today,
                provider="identity",
                retrieved_at=dt.datetime.now(dt.UTC),
                is_stale=False,
            )

        direct = self._direct.get((base, quote))
        if direct is not None:
            return direct

        inverse = self._direct.get((quote, base))
        if inverse is not None and inverse.rate > 0:
            inv_rate = (Decimal("1") / inverse.rate).quantize(
                Decimal("0.00000001"), rounding=ROUND_HALF_UP
            )
            return FXRate(
                base_currency=base,
                quote_currency=quote,
                rate=inv_rate,
                rate_date=inverse.rate_date,
                provider=inverse.provider,
                retrieved_at=inverse.retrieved_at,
                is_stale=inverse.is_stale,
            )

        # Cross-rate via any shared pivot (preferring EUR or USD)
        pivots = ["EUR", "USD", *[c for c in sorted(self.currencies()) if c not in ("EUR", "USD")]]
        for pivot in pivots:
            if pivot in (base, quote):
                continue
            leg1 = self._direct_or_inverse(base, pivot)
            leg2 = self._direct_or_inverse(pivot, quote)
            if leg1 is not None and leg2 is not None:
                cross_rate = (leg1.rate * leg2.rate).quantize(
                    Decimal("0.00000001"), rounding=ROUND_HALF_UP
                )
                return FXRate(
                    base_currency=base,
                    quote_currency=quote,
                    rate=cross_rate,
                    rate_date=min(leg1.rate_date, leg2.rate_date),
                    provider=(
                        leg1.provider
                        if leg1.provider == leg2.provider
                        else f"{leg1.provider}+{leg2.provider}"
                    ),
                    retrieved_at=min(leg1.retrieved_at, leg2.retrieved_at),
                    is_stale=leg1.is_stale or leg2.is_stale,
                )
        return None

    def _direct_or_inverse(self, base: str, quote: str) -> FXRate | None:
        direct = self._direct.get((base, quote))
        if direct is not None:
            return direct
        inverse = self._direct.get((quote, base))
        if inverse is not None and inverse.rate > 0:
            inv_rate = (Decimal("1") / inverse.rate).quantize(
                Decimal("0.00000001"), rounding=ROUND_HALF_UP
            )
            return FXRate(
                base_currency=base,
                quote_currency=quote,
                rate=inv_rate,
                rate_date=inverse.rate_date,
                provider=inverse.provider,
                retrieved_at=inverse.retrieved_at,
                is_stale=inverse.is_stale,
            )
        return None

    def convert(
        self,
        amount: float | Decimal | None,
        from_currency: str | None,
        to_currency: str | None,
        *,
        unit: str | None = None,
        scope: str | None = None,
        evidence_status: str = "estimated",
    ) -> CanonicalMoney:
        """Convert an amount using Decimal math without mutating original currency/amount."""
        orig_curr = normalize_currency_code(from_currency)
        disp_curr = normalize_currency_code(to_currency)
        if amount is None or orig_curr is None:
            return CanonicalMoney(
                original_amount=None,
                original_currency=orig_curr,
                converted_amount=None,
                display_currency=disp_curr,
                unit=unit,
                scope=scope,
                evidence_status="unavailable",
                conversion_status=(
                    "unavailable"
                    if orig_curr and disp_curr and orig_curr != disp_curr
                    else "not_needed"
                ),
            )
        try:
            orig_dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            return CanonicalMoney(
                original_amount=None,
                original_currency=orig_curr,
                converted_amount=None,
                display_currency=disp_curr,
                unit=unit,
                scope=scope,
                evidence_status="unavailable",
                conversion_status="unavailable",
            )

        if disp_curr is None or orig_curr == disp_curr:
            return CanonicalMoney(
                original_amount=orig_dec,
                original_currency=orig_curr,
                converted_amount=orig_dec,
                display_currency=disp_curr or orig_curr,
                fx_rate=Decimal("1"),
                fx_provider="identity",
                unit=unit,
                scope=scope,
                evidence_status=evidence_status,
                conversion_status="not_needed",
            )

        fx = self.get_rate(orig_curr, disp_curr)
        if fx is None:
            return CanonicalMoney(
                original_amount=orig_dec,
                original_currency=orig_curr,
                converted_amount=None,
                display_currency=disp_curr,
                unit=unit,
                scope=scope,
                evidence_status=evidence_status,
                conversion_status="unavailable",
            )

        converted = (orig_dec * fx.rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return CanonicalMoney(
            original_amount=orig_dec,
            original_currency=orig_curr,
            converted_amount=converted,
            display_currency=disp_curr,
            fx_rate=fx.rate,
            fx_rate_date=fx.rate_date,
            fx_retrieved_at=fx.retrieved_at,
            fx_provider=fx.provider,
            unit=unit,
            scope=scope,
            evidence_status=evidence_status,
            conversion_status="stale" if fx.is_stale else "converted",
        )


class CanonicalMoney(BaseModel):
    """Canonical money contract preserving original and converted amounts with FX provenance."""

    model_config = ConfigDict(extra="ignore")

    original_amount: Decimal | None = None
    original_currency: str | None = None
    converted_amount: Decimal | None = None
    display_currency: str | None = None
    fx_rate: Decimal | None = None
    fx_rate_date: dt.date | None = None
    fx_retrieved_at: dt.datetime | None = None
    fx_provider: str | None = None
    unit: str | None = None
    scope: str | None = None
    evidence_status: str = "unverified"
    conversion_status: Literal["not_needed", "converted", "stale", "unavailable"] = "not_needed"

    @field_validator("original_currency", "display_currency", mode="before")
    @classmethod
    def _clean_currency(cls, value: Any) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(str(value))


__all__ = [
    "FX_INDICATIVE_DISCLAIMER",
    "FX_STALE_MAX_AGE_DAYS",
    "SUPPORTED_CURRENCIES",
    "CanonicalMoney",
    "FXRate",
    "FXRateTable",
    "ParsedMoneyResult",
    "infer_price_scope",
    "normalize_currency_code",
    "parse_monetary_text",
    "resolve_explicit_or_parsed_money",
]
