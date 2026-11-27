'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  BedDouble,
  CalendarDays,
  CheckCircle2,
  Clock,
  Compass,
  ExternalLink,
  Info,
  Lock,
  MapPin,
  ShieldAlert,
  Sparkles,
  Users,
  Wallet,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from '@/components/ui/item';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import {
  activityTypeLabel,
  formatActivityDuration,
  formatActivityTime,
} from '@/features/trip-creation/services/itinerary-mapping';
import {
  formatPriceSourceLabel,
  formatPricingBasisLabel,
  formatResearchDate,
  formatResearchMoney,
  priceStatusLabel,
} from '@/features/trip-creation/services/research-mapping';
import {
  getSharedTrip,
  TripApiError,
} from '@/features/trip-creation/services/trip-api';
import { formatBudget } from '@/features/trip-creation/services/trip-mapping';
import type {
  ApiSharedBudgetBreakdownItem,
  ApiSharedTripResponse,
  ApiTravelDates,
} from '@/features/trip-creation/types/api';
import type { ActivityType } from '@/features/trip-creation/types/itinerary';

function formatSharedDates(
  dates: ApiTravelDates | null,
  durationDays: number | null
): string {
  const parts: string[] = [];
  if (dates) {
    if (dates.start_date && dates.end_date) {
      parts.push(
        `${formatResearchDate(dates.start_date)} – ${formatResearchDate(dates.end_date)}`
      );
    } else if (dates.start_date) {
      parts.push(`From ${formatResearchDate(dates.start_date)}`);
    } else if (dates.description) {
      parts.push(dates.description);
    } else if (dates.month && dates.year) {
      parts.push(
        new Date(dates.year, dates.month - 1, 1).toLocaleDateString(undefined, {
          month: 'long',
          year: 'numeric',
        })
      );
    }
  }
  if (durationDays) {
    parts.push(`${durationDays} day${durationDays === 1 ? '' : 's'}`);
  }
  return parts.length > 0 ? parts.join(' · ') : 'Dates flexible';
}

function formatMoneyRange(
  low: number | null | undefined,
  high: number | null | undefined,
  currency: string | null | undefined
): string | null {
  const cur = currency ?? 'USD';
  const lowTxt = formatResearchMoney(low ?? null, cur);
  const highTxt = formatResearchMoney(high ?? null, cur);
  if (lowTxt && highTxt && low !== high) {
    return `${lowTxt} – ${highTxt}`;
  }
  return lowTxt ?? highTxt;
}

function BreakdownList({
  items,
  defaultCurrency,
}: {
  items: ApiSharedBudgetBreakdownItem[];
  defaultCurrency: string;
}) {
  if (items.length === 0) return null;
  return (
    <ItemGroup className="gap-2">
      {items.map((item) => {
        const basis = formatPricingBasisLabel(
          item.pricing_basis ?? item.scope
        );
        const source = formatPriceSourceLabel(item.price_source);
        const amountText = item.is_missing
          ? 'Unverified'
          : (formatMoneyRange(
              item.amount_min ?? item.amount,
              item.amount_max ?? item.amount,
              item.currency ?? defaultCurrency
            ) ?? '—');
        return (
          <Item key={item.category} variant="outline" size="sm">
            <ItemContent>
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{item.category}</ItemTitle>
                {basis && !item.is_missing && (
                  <Badge variant="outline" className="text-[10px] font-normal">
                    {basis}
                  </Badge>
                )}
                {source && (
                  <Badge
                    variant="secondary"
                    className="text-[10px] font-normal"
                  >
                    {source}
                  </Badge>
                )}
              </div>
              {item.calculation_label && !item.is_missing && (
                <ItemDescription>{item.calculation_label}</ItemDescription>
              )}
              {item.assumption_note && (
                <ItemDescription>{item.assumption_note}</ItemDescription>
              )}
              {item.note && <ItemDescription>{item.note}</ItemDescription>}
            </ItemContent>
            <span className="text-sm font-medium">{amountText}</span>
          </Item>
        );
      })}
    </ItemGroup>
  );
}

export function SharedTripView({
  token,
  initialData = null,
}: {
  token: string;
  initialData?: ApiSharedTripResponse | null;
}) {
  const [data, setData] = useState<ApiSharedTripResponse | null>(initialData);
  const [loading, setLoading] = useState(initialData === null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (initialData !== null) {
      return;
    }
    const controller = new AbortController();
    void getSharedTrip(token, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setData(res);
          setErrorMessage(null);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setData(null);
        if (err instanceof TripApiError) {
          setErrorMessage(err.message);
        } else {
          setErrorMessage(
            'This shared trip link is invalid, expired, or has been revoked.'
          );
        }
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [token, initialData]);

  return (
    <div className="bg-background min-h-dvh">
      <header className="border-border bg-background/90 sticky top-0 z-20 border-b backdrop-blur-md">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="bg-accent flex size-8 items-center justify-center rounded-xl text-white">
              <Compass size={17} />
            </div>
            <div>
              <p className="text-sm font-bold tracking-tight">
                PlanMyTravel<span className="text-accent">.</span>
              </p>
              <p className="text-muted-foreground text-[11px]">
                Shared read-only trip plan
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="gap-1 text-xs">
              <Lock className="size-3" />
              Read-only
            </Badge>
            <Link
              href="/trips/new"
              className="border-border hover:bg-muted inline-flex h-8 items-center justify-center rounded-lg border px-3 text-xs font-medium transition-colors"
            >
              Plan your own trip
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 px-4 py-8">
        {loading ? (
          <Card className="mx-auto max-w-lg border-dashed shadow-none">
            <CardContent className="text-muted-foreground flex items-center justify-center gap-3 py-12">
              <Spinner />
              <span className="text-sm">Loading shared trip…</span>
            </CardContent>
          </Card>
        ) : errorMessage || !data ? (
          <Card className="mx-auto max-w-lg shadow-none">
            <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
              <div className="bg-destructive/10 text-destructive flex size-10 items-center justify-center rounded-full">
                <ShieldAlert size={18} />
              </div>
              <div className="space-y-1">
                <h1 className="text-base font-semibold">
                  Shared trip unavailable
                </h1>
                <p className="text-muted-foreground text-sm">
                  {errorMessage ||
                    'This shared trip link is invalid, expired, or has been revoked.'}
                </p>
              </div>
              <Link
                href="/"
                className="bg-primary text-primary-foreground hover:bg-primary/90 mt-2 inline-flex h-9 items-center justify-center rounded-xl px-4 text-sm font-medium"
              >
                Explore PlanMyTravel
              </Link>
            </CardContent>
          </Card>
        ) : (
          <>
            {/* Overview */}
            <Card>
              <CardHeader className="space-y-2">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <CardTitle className="text-2xl">
                      {data.itinerary?.title || data.overview.display_name}
                    </CardTitle>
                    <p className="text-muted-foreground mt-1 text-sm">
                      {data.overview.destination || data.overview.display_name}
                      {data.overview.departure_location
                        ? ` · Departing from ${data.overview.departure_location}`
                        : ''}
                    </p>
                  </div>
                  {data.itinerary && (
                    <Badge
                      variant={
                        data.itinerary.status === 'finalized'
                          ? 'default'
                          : 'outline'
                      }
                      className="capitalize"
                    >
                      v{data.itinerary.version_number} · {data.itinerary.status}
                    </Badge>
                  )}
                </div>

                <div className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1.5 pt-1 text-xs">
                  <span className="flex items-center gap-1">
                    <CalendarDays className="size-3.5" />
                    {formatSharedDates(
                      data.overview.travel_dates,
                      data.overview.duration_days
                    )}
                  </span>
                  {data.overview.travellers && (
                    <span className="flex items-center gap-1">
                      <Users className="size-3.5" />
                      {data.overview.travellers} traveller
                      {data.overview.travellers === 1 ? '' : 's'}
                      {data.overview.rooms
                        ? `, ${data.overview.rooms} room${data.overview.rooms === 1 ? '' : 's'}`
                        : ''}
                    </span>
                  )}
                  {data.expires_at && (
                    <span className="flex items-center gap-1">
                      <Clock className="size-3.5" />
                      Link expires {formatResearchDate(data.expires_at)}
                    </span>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {data.research_overview && (
                  <p className="text-muted-foreground text-sm leading-relaxed">
                    {data.research_overview}
                  </p>
                )}
                {(data.overview.travel_style ||
                  data.overview.accommodation_preference ||
                  data.overview.interests.length > 0) && (
                  <div className="flex flex-wrap gap-1.5">
                    {data.overview.travel_style && (
                      <Badge variant="secondary">
                        Style: {data.overview.travel_style}
                      </Badge>
                    )}
                    {data.overview.accommodation_preference && (
                      <Badge variant="secondary">
                        Stay: {data.overview.accommodation_preference}
                      </Badge>
                    )}
                    {data.overview.interests.map((interest) => (
                      <Badge key={interest} variant="outline">
                        {interest}
                      </Badge>
                    ))}
                  </div>
                )}
                {data.highlights.length > 0 && (
                  <div className="bg-muted/30 rounded-xl p-3 text-xs">
                    <p className="mb-1.5 flex items-center gap-1.5 font-semibold">
                      <Sparkles className="text-accent size-3.5" />
                      Trip highlights
                    </p>
                    <ul className="text-muted-foreground list-disc space-y-1 pl-4">
                      {data.highlights.map((h) => (
                        <li key={h}>{h}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Budget Summary */}
            {(data.itinerary?.budget_analysis ||
              data.budget ||
              data.overview.stated_budget) && (
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="flex items-center gap-2">
                      <Wallet className="text-accent size-4" />
                      Budget Summary
                    </CardTitle>
                    {(data.itinerary?.budget_analysis?.completeness_status ||
                      data.budget?.completeness_status) && (
                      <Badge variant="outline" className="capitalize">
                        {data.itinerary?.budget_analysis?.completeness_status ??
                          data.budget?.completeness_status}{' '}
                        estimate
                      </Badge>
                    )}
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  {data.itinerary?.budget_analysis ? (
                    <>
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <div className="flex flex-wrap items-baseline gap-2.5">
                          <span className="text-xl font-bold">
                            {formatResearchMoney(
                              data.itinerary.budget_analysis
                                .total_estimated_cost ??
                                data.itinerary.total_cost,
                              data.itinerary.budget_analysis.currency
                            ) ?? 'Unavailable'}
                          </span>
                          {data.itinerary.budget_analysis
                            .per_person_estimate !== null && (
                            <span className="text-muted-foreground text-xs">
                              (
                              {formatResearchMoney(
                                data.itinerary.budget_analysis
                                  .per_person_estimate,
                                data.itinerary.budget_analysis.currency
                              )}{' '}
                              / person)
                            </span>
                          )}
                        </div>
                        {data.itinerary.budget_analysis.is_within_budget ===
                          true && (
                          <Badge variant="secondary" className="gap-1">
                            <CheckCircle2 className="size-3" />
                            Within budget
                          </Badge>
                        )}
                        {data.itinerary.budget_analysis.is_within_budget ===
                          false && (
                          <Badge variant="destructive">
                            Exceeds target budget
                          </Badge>
                        )}
                      </div>
                      {data.itinerary.budget_analysis.missing_categories
                        .length > 0 && (
                        <Alert>
                          <AlertTriangle className="size-4" />
                          <AlertTitle>Unpriced budget categories</AlertTitle>
                          <AlertDescription className="text-xs">
                            Missing or unverified:{' '}
                            {data.itinerary.budget_analysis.missing_categories.join(
                              ', '
                            )}
                            . Verify live prices before booking.
                          </AlertDescription>
                        </Alert>
                      )}
                      {data.itinerary.budget_analysis.explanation && (
                        <p className="text-muted-foreground text-xs">
                          {data.itinerary.budget_analysis.explanation}
                        </p>
                      )}
                      <BreakdownList
                        items={data.itinerary.budget_analysis.breakdown}
                        defaultCurrency={
                          data.itinerary.budget_analysis.currency
                        }
                      />
                    </>
                  ) : data.budget ? (
                    <>
                      <div className="flex flex-wrap items-baseline gap-2.5">
                        <span className="text-xl font-bold">
                          {formatResearchMoney(
                            data.budget.total_estimate,
                            data.budget.currency ?? 'USD'
                          ) ?? 'Insufficient pricing evidence'}
                        </span>
                        {data.budget.per_person_estimate !== null && (
                          <span className="text-muted-foreground text-xs">
                            (
                            {formatResearchMoney(
                              data.budget.per_person_estimate,
                              data.budget.currency ?? 'USD'
                            )}{' '}
                            / person)
                          </span>
                        )}
                      </div>
                      {data.budget.missing_categories.length > 0 && (
                        <Alert>
                          <AlertTriangle className="size-4" />
                          <AlertTitle>Unpriced budget categories</AlertTitle>
                          <AlertDescription className="text-xs">
                            Missing or unverified:{' '}
                            {data.budget.missing_categories.join(', ')}.
                          </AlertDescription>
                        </Alert>
                      )}
                      {data.budget.budget_fit_explanation && (
                        <p className="text-muted-foreground text-xs">
                          {data.budget.budget_fit_explanation}
                        </p>
                      )}
                      <BreakdownList
                        items={data.budget.breakdown}
                        defaultCurrency={data.budget.currency ?? 'USD'}
                      />
                    </>
                  ) : (
                    data.overview.stated_budget && (
                      <p className="text-sm font-medium">
                        Target budget:{' '}
                        {formatBudget({
                          amount: data.overview.stated_budget.amount ?? 0,
                          currency:
                            data.overview.stated_budget.currency ?? 'USD',
                          scope:
                            data.overview.stated_budget.basis === 'per_person'
                              ? 'per person'
                              : 'total',
                        })}
                      </p>
                    )
                  )}
                </CardContent>
              </Card>
            )}

            {/* Accommodation */}
            {data.accommodation && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <BedDouble className="text-accent size-4" />
                    Accommodation
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  {data.accommodation.overview && (
                    <p className="text-muted-foreground text-xs leading-relaxed">
                      {data.accommodation.overview}
                    </p>
                  )}
                  {data.accommodation.tier_recommendation_reason && (
                    <Alert>
                      <Info className="size-4" />
                      <AlertTitle className="text-xs font-semibold">
                        {data.accommodation.recommended_tier
                          ? `Recommended tier: ${data.accommodation.recommended_tier}`
                          : 'Stay recommendation'}
                      </AlertTitle>
                      <AlertDescription className="text-xs">
                        {data.accommodation.tier_recommendation_reason}
                      </AlertDescription>
                    </Alert>
                  )}
                  {data.accommodation.hotels.length > 0 && (
                    <ItemGroup className="gap-2">
                      {(data.accommodation.hotels.some((h) => h.is_selected)
                        ? data.accommodation.hotels.filter((h) => h.is_selected)
                        : data.accommodation.hotels.slice(0, 4)
                      ).map((hotel) => {
                        const stayPrice = formatMoneyRange(
                          hotel.total_stay_price_min ?? hotel.total_stay_price,
                          hotel.total_stay_price_max ?? hotel.total_stay_price,
                          hotel.currency
                        );
                        const linkUrl =
                          hotel.listing_url ?? hotel.booking_links[0]?.url;
                        return (
                          <Item key={hotel.name} variant="outline" size="sm">
                            <ItemContent>
                              <div className="flex flex-wrap items-center gap-1.5">
                                <ItemTitle>{hotel.name}</ItemTitle>
                                {hotel.is_selected && (
                                  <Badge
                                    variant="default"
                                    className="text-[10px]"
                                  >
                                    Selected
                                  </Badge>
                                )}
                                {hotel.tier && (
                                  <Badge
                                    variant="outline"
                                    className="text-[10px] capitalize"
                                  >
                                    {hotel.tier}
                                  </Badge>
                                )}
                                <Badge
                                  variant="secondary"
                                  className="text-[10px]"
                                >
                                  {priceStatusLabel(hotel.price_status)}
                                </Badge>
                              </div>
                              {(hotel.area || hotel.address) && (
                                <ItemDescription>
                                  {[hotel.area, hotel.address]
                                    .filter(Boolean)
                                    .join(' · ')}
                                </ItemDescription>
                              )}
                              {linkUrl && (
                                <a
                                  href={linkUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-accent mt-1 inline-flex items-center gap-1 text-xs font-medium hover:underline"
                                >
                                  View booking options
                                  <ExternalLink className="size-3" />
                                </a>
                              )}
                            </ItemContent>
                            <span className="text-sm font-medium">
                              {stayPrice ?? 'Rate unavailable'}
                            </span>
                          </Item>
                        );
                      })}
                    </ItemGroup>
                  )}
                </CardContent>
              </Card>
            )}

            {/* Day-wise Itinerary */}
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <CalendarDays className="text-accent size-4" />
                  Day-wise Itinerary
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-5">
                {!data.itinerary || data.itinerary.days.length === 0 ? (
                  <p className="text-muted-foreground text-sm">
                    No day-by-day itinerary has been generated for this trip
                    yet.
                  </p>
                ) : (
                  data.itinerary.days.map((day, idx) => (
                    <div key={day.day_number} className="space-y-3">
                      {idx > 0 && <Separator />}
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h3 className="text-base font-semibold">
                            Day {day.day_number}: {day.title}
                          </h3>
                          {day.date && (
                            <span className="text-muted-foreground text-xs">
                              {formatResearchDate(day.date)}
                            </span>
                          )}
                        </div>
                        {(day.theme || day.geographic_zone) && (
                          <p className="text-muted-foreground text-xs">
                            {[day.theme, day.geographic_zone]
                              .filter(Boolean)
                              .join(' · ')}
                          </p>
                        )}
                        {day.description && (
                          <p className="text-muted-foreground text-xs leading-relaxed">
                            {day.description}
                          </p>
                        )}
                      </div>

                      <div className="space-y-2.5">
                        {day.activities.map((act) => {
                          const timeStr = formatActivityTime(
                            act.start_time,
                            act.end_time
                          );
                          const durStr = formatActivityDuration(
                            act.duration_minutes
                          );
                          const costStr =
                            act.cost_amount && act.cost_amount > 0
                              ? formatResearchMoney(
                                  act.cost_amount,
                                  act.currency ??
                                    data.itinerary?.currency ??
                                    null
                                )
                              : null;
                          return (
                            <div
                              key={`${day.day_number}-${act.order_index}-${act.title}`}
                              className="border-border bg-muted/20 rounded-xl border p-3"
                            >
                              <div className="flex flex-wrap items-start justify-between gap-2">
                                <div className="space-y-1">
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    <span className="text-sm font-medium">
                                      {act.title}
                                    </span>
                                    <Badge
                                      variant="outline"
                                      className="text-[10px]"
                                    >
                                      {activityTypeLabel(
                                        act.activity_type as ActivityType
                                      )}
                                    </Badge>
                                  </div>
                                  {(timeStr || durStr) && (
                                    <p className="text-muted-foreground flex items-center gap-1 text-xs">
                                      <Clock className="size-3" />
                                      {[timeStr, durStr]
                                        .filter(Boolean)
                                        .join(' · ')}
                                    </p>
                                  )}
                                  {(act.location_name ||
                                    act.location_address) && (
                                    <p className="text-muted-foreground flex items-center gap-1 text-xs">
                                      <MapPin className="size-3" />
                                      {[
                                        act.location_name,
                                        act.location_address,
                                      ]
                                        .filter(Boolean)
                                        .join(' — ')}
                                    </p>
                                  )}
                                  {act.description && (
                                    <p className="text-muted-foreground text-xs leading-relaxed">
                                      {act.description}
                                    </p>
                                  )}
                                </div>
                                {costStr && (
                                  <span className="text-xs font-semibold">
                                    {costStr}
                                  </span>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      {day.notes && (
                        <p className="text-muted-foreground text-xs italic">
                          Note: {day.notes}
                        </p>
                      )}
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            {/* Practical Info & Disclaimers */}
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Info className="text-accent size-4" />
                  Travel Notes &amp; Sources
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {data.practical_info && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    {(
                      [
                        ['Visa & entry', data.practical_info.visa],
                        ['Safety', data.practical_info.safety],
                        ['Health', data.practical_info.health],
                        ['Money & currency', data.practical_info.money],
                        ['Connectivity', data.practical_info.connectivity],
                        ['Local customs', data.practical_info.local_customs],
                        [
                          'Best time to visit',
                          data.practical_info.best_time_to_visit,
                        ],
                        ['Packing', data.practical_info.packing],
                      ] as const
                    ).map(([label, val]) =>
                      val ? (
                        <div
                          key={label}
                          className="border-border rounded-xl border p-3 text-xs"
                        >
                          <p className="font-semibold">{label}</p>
                          <p className="text-muted-foreground mt-1 leading-relaxed">
                            {val}
                          </p>
                        </div>
                      ) : null
                    )}
                  </div>
                )}

                <Alert>
                  <AlertTriangle className="size-4" />
                  <AlertTitle>Pricing &amp; research disclaimer</AlertTitle>
                  <AlertDescription className="text-xs">
                    {data.pricing_disclaimer}
                  </AlertDescription>
                </Alert>

                {data.sources.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs font-semibold tracking-wider uppercase">
                      Sources
                    </p>
                    <ul className="space-y-1 text-xs">
                      {data.sources.slice(0, 15).map((src) => (
                        <li key={src.url} className="truncate">
                          <a
                            href={src.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-accent hover:underline"
                          >
                            {src.title}
                          </a>{' '}
                          <span className="text-muted-foreground">
                            ({src.domain} · {src.verification})
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </CardContent>
            </Card>
          </>
        )}
      </main>
    </div>
  );
}
