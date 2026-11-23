'use client';

import type {
  ResearchAccommodation,
  ResearchAttraction,
  ResearchBudget,
  ResearchDayTrip,
  ResearchLocalExperience,
  ResearchPracticalInfo,
  ResearchRestaurant,
  ResearchResult,
  ResearchSource,
  ResearchTransportation,
} from '@/features/trip-creation/types/trip-profile';
import {
  formatResearchDate,
  formatResearchMoney,
  priceStatusLabel,
} from '@/features/trip-creation/services/research-mapping';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { MessageSources } from './message-sources';
import { Badge } from '@/components/ui/badge';
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from '@/components/ui/accordion';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from '@/components/ui/item';
import {
  BedDouble,
  Car,
  Check,
  Clock,
  Compass,
  Info,
  MapPin,
  PlaneTakeoff,
  Sparkles,
  Star,
  TrainFront,
  Utensils,
  Wallet,
} from 'lucide-react';
import { ConfidenceBadge, EntityImage, ExternalLinksBar } from './entity-image';

interface ResearchResultsProps {
  result: ResearchResult;
  onSelectBookingOption?: (selection: {
    hotelId?: string;
    routeId?: string;
  }) => void;
  selectingOptionId?: string | null;
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h3 className="text-foreground text-sm font-semibold">{children}</h3>;
}

function Attractions({
  attractions,
  destination,
}: {
  attractions: ResearchAttraction[];
  destination?: string;
}) {
  if (attractions.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Attractions and landmarks</SectionTitle>
      <ItemGroup className="gap-2">
        {attractions.map((attraction) => (
          <Item
            key={attraction.id ?? attraction.name}
            variant="outline"
            className="items-start gap-3"
          >
            <EntityImage
              image={attraction.image}
              alt={attraction.name}
              compact
              className="size-16 shrink-0"
            />
            <ItemContent className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{attraction.name}</ItemTitle>
                <Badge variant="outline" className="capitalize">
                  {attraction.category}
                </Badge>
                {attraction.isDayTrip && (
                  <Badge variant="secondary">Day trip</Badge>
                )}
                <ConfidenceBadge confidence={attraction.confidenceStatus} />
              </div>
              <ItemDescription className="line-clamp-none">
                {attraction.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {(attraction.geographicZone || attraction.location) && (
                  <span className="inline-flex items-center gap-1 capitalize">
                    <MapPin className="size-3" />
                    {attraction.geographicZone ?? attraction.location}
                  </span>
                )}
                {attraction.estimatedDuration && (
                  <span className="inline-flex items-center gap-1">
                    <Clock className="size-3" />
                    {attraction.estimatedDuration}
                  </span>
                )}
                {attraction.openingHours ? (
                  <span>Hours: {attraction.openingHours}</span>
                ) : (
                  <span>Hours: Verify locally</span>
                )}
                {attraction.rating !== null &&
                  attraction.rating !== undefined && (
                    <span className="inline-flex items-center gap-1">
                      <Star className="size-3" />
                      {attraction.rating}
                      {attraction.reviewCount
                        ? ` (${attraction.reviewCount})`
                        : ''}
                    </span>
                  )}
              </div>
              {attraction.priceNote && (
                <p className="text-muted-foreground mt-1 text-xs">
                  {attraction.priceNote}
                </p>
              )}
              <ExternalLinksBar
                links={attraction.bookingLinks}
                imageSearchUrl={
                  attraction.image?.imageSearchUrl ??
                  `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(
                    `${attraction.name} ${destination ?? ''}`.trim()
                  )}`
                }
                className="mt-2"
              />
            </ItemContent>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function LocalExperiences({
  experiences,
  destination,
}: {
  experiences: ResearchLocalExperience[];
  destination?: string;
}) {
  if (experiences.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Local experiences and tours</SectionTitle>
      <ItemGroup className="gap-2">
        {experiences.map((experience) => (
          <Item
            key={experience.id ?? experience.name}
            variant="outline"
            className="items-start gap-3"
          >
            <EntityImage
              image={experience.image}
              alt={experience.name}
              compact
              className="size-16 shrink-0"
            />
            <ItemContent className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{experience.name}</ItemTitle>
                <Badge variant="outline" className="capitalize">
                  {experience.category}
                </Badge>
                {experience.isDayTrip && (
                  <Badge variant="secondary">Excursion</Badge>
                )}
                <ConfidenceBadge confidence={experience.confidenceStatus} />
              </div>
              <ItemDescription className="line-clamp-none">
                {experience.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {experience.geographicZone && (
                  <span className="inline-flex items-center gap-1 capitalize">
                    <MapPin className="size-3" />
                    {experience.geographicZone}
                  </span>
                )}
                {experience.bestFor && (
                  <span>Best for {experience.bestFor}</span>
                )}
                {experience.priceNote && <span>{experience.priceNote}</span>}
              </div>
              <ExternalLinksBar
                links={experience.bookingLinks}
                imageSearchUrl={
                  experience.image?.imageSearchUrl ??
                  `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(
                    `${experience.name} ${destination ?? ''}`.trim()
                  )}`
                }
                className="mt-2"
              />
            </ItemContent>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function DayTrips({
  dayTrips,
  destination,
}: {
  dayTrips: ResearchDayTrip[];
  destination?: string;
}) {
  if (dayTrips.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Day trips and excursions</SectionTitle>
      <ItemGroup className="gap-2">
        {dayTrips.map((trip) => (
          <Item
            key={trip.id ?? trip.name}
            variant="outline"
            className="items-start gap-3"
          >
            <EntityImage
              image={trip.image}
              alt={trip.name}
              compact
              className="size-16 shrink-0"
            />
            <ItemContent className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{trip.name}</ItemTitle>
                {trip.region && (
                  <Badge variant="secondary">{trip.region}</Badge>
                )}
                <ConfidenceBadge confidence={trip.confidenceStatus} />
              </div>
              <ItemDescription className="line-clamp-none">
                {trip.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {trip.distanceNote && (
                  <span>Distance: {trip.distanceNote}</span>
                )}
                {trip.travelTimeNote && (
                  <span>Travel: {trip.travelTimeNote}</span>
                )}
                {trip.recommendedDuration && (
                  <span className="inline-flex items-center gap-1">
                    <Clock className="size-3" />
                    {trip.recommendedDuration}
                  </span>
                )}
                {trip.priceNote && <span>{trip.priceNote}</span>}
              </div>
              <ExternalLinksBar
                links={trip.bookingLinks}
                imageSearchUrl={
                  trip.image?.imageSearchUrl ??
                  `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(
                    `${trip.name} ${destination ?? ''}`.trim()
                  )}`
                }
                className="mt-2"
              />
            </ItemContent>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function Restaurants({
  restaurants,
  destination,
}: {
  restaurants: ResearchRestaurant[];
  destination?: string;
}) {
  if (restaurants.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Food and restaurants</SectionTitle>
      <ItemGroup className="gap-2">
        {restaurants.map((rest) => (
          <Item
            key={rest.id ?? rest.name}
            variant="outline"
            size="sm"
            className="items-start gap-3"
          >
            <ItemMedia variant="icon">
              <Utensils />
            </ItemMedia>
            <ItemContent className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{rest.name}</ItemTitle>
                <Badge variant="outline">{rest.cuisine}</Badge>
                <ConfidenceBadge confidence={rest.confidenceStatus} />
              </div>
              <ItemDescription className="line-clamp-none">
                {rest.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {(rest.area || rest.geographicZone) && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="size-3" />
                    {rest.area ?? rest.geographicZone}
                  </span>
                )}
                {rest.priceNote && <span>{rest.priceNote}</span>}
                {rest.rating !== null && (
                  <span className="inline-flex items-center gap-1">
                    <Star className="size-3" />
                    {rest.rating}
                    {rest.reviewCount ? ` (${rest.reviewCount})` : ''}
                  </span>
                )}
              </div>
              <ExternalLinksBar
                links={rest.bookingLinks}
                imageSearchUrl={
                  rest.image?.imageSearchUrl ??
                  `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(
                    `${rest.name} ${destination ?? ''}`.trim()
                  )}`
                }
                className="mt-2"
              />
            </ItemContent>
          </Item>
        ))}
      </ItemGroup>
    </section>
  );
}

function Budget({
  budget,
  selectionNote,
}: {
  budget: ResearchBudget;
  selectionNote?: string | null;
}) {
  const total = formatResearchMoney(budget.totalEstimate, budget.currency);
  const perPerson = formatResearchMoney(
    budget.perPersonEstimate,
    budget.currency
  );
  const stated = budget.statedBudget
    ? formatResearchMoney(
        budget.statedBudget.amount,
        budget.statedBudget.currency
      )
    : null;
  const remaining =
    budget.remainingBudget !== null && budget.remainingBudget !== undefined
      ? formatResearchMoney(budget.remainingBudget, budget.currency)
      : null;

  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle>Estimated budget</SectionTitle>
        {budget.completenessStatus && (
          <Badge variant="outline" className="text-xs capitalize">
            {budget.completenessStatus === 'complete'
              ? 'All core categories included'
              : budget.completenessStatus === 'partial'
                ? 'Partial estimate'
                : 'Incomplete estimate'}
          </Badge>
        )}
      </div>
      {selectionNote && (
        <p className="text-muted-foreground text-xs">{selectionNote}</p>
      )}

      <div className="grid gap-2 sm:grid-cols-2">
        <Item variant="muted">
          <ItemMedia variant="icon">
            <Wallet />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Total estimate</ItemTitle>
            <ItemDescription className="text-foreground text-base font-semibold">
              {total ?? 'Not verified'}
            </ItemDescription>
          </ItemContent>
        </Item>
        <Item variant="muted">
          <ItemMedia variant="icon">
            <Wallet />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Per person</ItemTitle>
            <ItemDescription className="text-foreground text-base font-semibold">
              {perPerson ?? 'Not verified'}
            </ItemDescription>
          </ItemContent>
        </Item>
      </div>

      {stated && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">Your budget: {stated}</span>
          {budget.withinBudget === true && (
            <Badge variant="secondary">
              Within budget{remaining ? ` (${remaining} buffer)` : ''}
            </Badge>
          )}
          {budget.withinBudget === false && (
            <Badge variant="destructive">Above budget</Badge>
          )}
          {budget.withinBudget === null &&
            budget.completenessStatus === 'incomplete' && (
              <Badge variant="outline">
                Needs missing costs to confirm fit
              </Badge>
            )}
        </div>
      )}

      {budget.missingCategories && budget.missingCategories.length > 0 && (
        <Alert>
          <AlertTitle>Unpriced budget categories</AlertTitle>
          <AlertDescription className="text-xs">
            Missing or unverified: {budget.missingCategories.join(', ')}. Verify
            live provider prices before finalizing.
          </AlertDescription>
        </Alert>
      )}

      {budget.breakdown.length > 0 && (
        <ItemGroup className="gap-2">
          {budget.breakdown.map((item) => (
            <Item key={item.category} variant="outline" size="sm">
              <ItemContent>
                <div className="flex flex-wrap items-center gap-1.5">
                  <ItemTitle>{item.category}</ItemTitle>
                  {item.scope && item.scope !== 'one_time' && (
                    <Badge
                      variant="outline"
                      className="text-[10px] font-normal"
                    >
                      {item.scope.replace(/_/g, ' ')}
                    </Badge>
                  )}
                </div>
                {item.note && <ItemDescription>{item.note}</ItemDescription>}
              </ItemContent>
              <span className="text-sm font-medium">
                {item.isMissing
                  ? 'Unverified'
                  : (formatResearchMoney(
                      item.amount,
                      item.currency ?? budget.currency
                    ) ?? '—')}
              </span>
            </Item>
          ))}
        </ItemGroup>
      )}

      {budget.notes.length > 0 && (
        <ul className="text-muted-foreground list-disc space-y-1 pl-4 text-xs">
          {budget.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RouteGroup({
  title,
  routes,
  icon,
  onSelectRoute,
  selectingOptionId,
}: {
  title: string;
  routes: NonNullable<ResearchTransportation['routes']>;
  icon: React.ReactNode;
  onSelectRoute?: (routeId: string) => void;
  selectingOptionId?: string | null;
}) {
  if (routes.length === 0) return null;

  return (
    <div className="flex flex-col gap-2">
      <p className="text-foreground text-xs font-semibold">{title}</p>
      <ItemGroup className="gap-2">
        {routes.map((route, idx) => {
          const fare =
            route.priceAmount !== null
              ? formatResearchMoney(route.priceAmount, route.priceCurrency)
              : null;
          return (
            <Item
              key={route.id ?? `${route.mode}-${idx}`}
              variant={route.isSelected ? 'muted' : 'outline'}
              size="sm"
            >
              <ItemMedia variant="icon">{icon}</ItemMedia>
              <ItemContent className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <ItemTitle className="capitalize">
                      {route.mode}
                      {route.departureLocation && route.arrivalLocation
                        ? `: ${route.departureLocation} to ${route.arrivalLocation}`
                        : ''}
                    </ItemTitle>
                    {route.operator && (
                      <Badge variant="outline">{route.operator}</Badge>
                    )}
                    {route.trainNumber && (
                      <Badge variant="outline">#{route.trainNumber}</Badge>
                    )}
                    {route.cabinOrClass && (
                      <Badge variant="outline">{route.cabinOrClass}</Badge>
                    )}
                    {route.priceStatus && (
                      <Badge
                        variant="outline"
                        className="text-[10px] font-normal"
                      >
                        {priceStatusLabel(route.priceStatus)}
                      </Badge>
                    )}
                    <ConfidenceBadge confidence={route.confidenceStatus} />
                  </div>
                  {onSelectRoute && route.id && route.priceAmount !== null && (
                    <Button
                      type="button"
                      size="sm"
                      variant={route.isSelected ? 'default' : 'outline'}
                      disabled={selectingOptionId === route.id}
                      onClick={() => onSelectRoute(route.id!)}
                      className="h-7 px-2 text-xs"
                    >
                      {route.isSelected && <Check className="mr-1 size-3" />}
                      {route.isSelected ? 'Selected' : 'Use in budget'}
                    </Button>
                  )}
                </div>
                <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  {(route.originCode || route.destinationCode) && (
                    <span>
                      {route.originCode ?? '—'} → {route.destinationCode ?? '—'}
                    </span>
                  )}
                  {(route.departureTime || route.arrivalTime) && (
                    <span>
                      {route.departureTime ?? '—'} – {route.arrivalTime ?? '—'}
                    </span>
                  )}
                  {route.durationNote && (
                    <span>Duration: {route.durationNote}</span>
                  )}
                  {route.stops !== null && route.stops !== undefined && (
                    <span>
                      {route.stops === 0
                        ? 'Non-stop'
                        : `${route.stops} stop(s)`}
                    </span>
                  )}
                  {fare ? (
                    <span className="text-foreground font-medium">
                      {fare} ({route.priceScope.replace(/_/g, ' ')})
                    </span>
                  ) : (
                    route.priceNote && <span>{route.priceNote}</span>
                  )}
                  {route.lastResearchedAt && (
                    <span>
                      Checked {formatResearchDate(route.lastResearchedAt)}
                    </span>
                  )}
                </div>
                <ExternalLinksBar links={route.bookingLinks} className="mt-2" />
              </ItemContent>
            </Item>
          );
        })}
      </ItemGroup>
    </div>
  );
}

function Transportation({
  transportation,
  onSelectRoute,
  selectingOptionId,
}: {
  transportation: ResearchTransportation;
  onSelectRoute?: (routeId: string) => void;
  selectingOptionId?: string | null;
}) {
  const routes = transportation.routes ?? [];
  const transfers = transportation.transfers ?? [];
  const flightRoutes = routes.filter((r) => /flight|air/i.test(r.mode));
  const trainRoutes = routes.filter((r) => /train|rail/i.test(r.mode));
  const otherRoutes = routes.filter(
    (r) => !/flight|air|train|rail/i.test(r.mode)
  );

  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground leading-6">
        {transportation.overview}
      </p>

      <RouteGroup
        title="Flights"
        routes={flightRoutes}
        icon={<PlaneTakeoff />}
        onSelectRoute={onSelectRoute}
        selectingOptionId={selectingOptionId}
      />
      <RouteGroup
        title="Trains & rail"
        routes={trainRoutes}
        icon={<TrainFront />}
        onSelectRoute={onSelectRoute}
        selectingOptionId={selectingOptionId}
      />
      <RouteGroup
        title="Buses & intercity routes"
        routes={otherRoutes}
        icon={<Compass />}
        onSelectRoute={onSelectRoute}
        selectingOptionId={selectingOptionId}
      />

      {transfers.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-foreground text-xs font-semibold">
            Airport, station & local transfers
          </p>
          <ItemGroup className="gap-2">
            {transfers.map((tr) => (
              <Item key={tr.id ?? tr.name} variant="outline" size="sm">
                <ItemMedia variant="icon">
                  <Car />
                </ItemMedia>
                <ItemContent className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <ItemTitle>{tr.name}</ItemTitle>
                    {tr.provider && (
                      <Badge variant="outline">{tr.provider}</Badge>
                    )}
                    {tr.isApproximate && (
                      <Badge
                        variant="outline"
                        className="text-[10px] font-normal"
                      >
                        Approximate route
                      </Badge>
                    )}
                    {tr.priceStatus && (
                      <Badge
                        variant="outline"
                        className="text-[10px] font-normal"
                      >
                        {priceStatusLabel(tr.priceStatus)}
                      </Badge>
                    )}
                  </div>
                  {tr.route && (
                    <p className="text-muted-foreground text-xs">{tr.route}</p>
                  )}
                  <ItemDescription className="line-clamp-none">
                    {tr.description}
                  </ItemDescription>
                  <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 text-xs">
                    {tr.durationNote && <span>{tr.durationNote}</span>}
                    {tr.priceAmount !== null && tr.priceAmount !== undefined ? (
                      <span className="text-foreground font-medium">
                        {formatResearchMoney(
                          tr.priceAmount,
                          tr.priceCurrency ?? null
                        )}{' '}
                        ({(tr.priceScope ?? 'one_time').replace(/_/g, ' ')})
                      </span>
                    ) : (
                      tr.priceNote && <span>{tr.priceNote}</span>
                    )}
                  </div>
                  <ExternalLinksBar links={tr.bookingLinks} className="mt-2" />
                </ItemContent>
              </Item>
            ))}
          </ItemGroup>
        </div>
      )}

      {transportation.options.length > 0 && (
        <ItemGroup className="gap-2">
          {transportation.options.map((option) => (
            <Item key={option.mode} variant="outline" size="sm">
              <ItemMedia variant="icon">
                <Compass />
              </ItemMedia>
              <ItemContent>
                <ItemTitle className="capitalize">{option.mode}</ItemTitle>
                <ItemDescription className="line-clamp-none">
                  {option.description}
                </ItemDescription>
                {option.costEstimate && (
                  <p className="text-muted-foreground text-xs">
                    {option.costEstimate}
                  </p>
                )}
                {option.tips && (
                  <p className="text-muted-foreground text-xs">{option.tips}</p>
                )}
              </ItemContent>
            </Item>
          ))}
        </ItemGroup>
      )}
    </div>
  );
}

function Accommodation({
  accommodation,
  destination,
  onSelectHotel,
  selectingOptionId,
}: {
  accommodation: ResearchAccommodation;
  destination?: string;
  onSelectHotel?: (hotelId: string) => void;
  selectingOptionId?: string | null;
}) {
  const hotels = accommodation.hotels ?? [];

  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground leading-6">
        {accommodation.overview}
      </p>

      {hotels.length > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-foreground text-xs font-semibold">
              Recommended properties and booking comparison
            </p>
            <span className="text-muted-foreground text-[11px]">
              Booking links open external provider sites
            </span>
          </div>
          <ItemGroup className="gap-2">
            {hotels.map((hotel) => (
              <Item
                key={hotel.id ?? hotel.name}
                variant={hotel.isSelected ? 'muted' : 'outline'}
                className="items-start gap-3"
              >
                <EntityImage
                  image={hotel.image}
                  alt={hotel.name}
                  compact
                  className="size-16 shrink-0"
                />
                <ItemContent className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <ItemTitle>{hotel.name}</ItemTitle>
                      <Badge
                        variant="outline"
                        className="text-[10px] capitalize"
                      >
                        {hotel.accommodationType}
                      </Badge>
                      {hotel.recommendationLabel && (
                        <Badge variant="default" className="text-[10px]">
                          {hotel.recommendationLabel}
                        </Badge>
                      )}
                      {hotel.matchesBudget === true && (
                        <Badge variant="secondary" className="text-[10px]">
                          Within budget target
                        </Badge>
                      )}
                      {hotel.priceStatus && (
                        <Badge
                          variant="outline"
                          className="text-[10px] font-normal"
                        >
                          {priceStatusLabel(hotel.priceStatus)}
                        </Badge>
                      )}
                      <ConfidenceBadge confidence={hotel.confidenceStatus} />
                    </div>
                    {onSelectHotel &&
                      hotel.id &&
                      hotel.pricePerNight !== null && (
                        <Button
                          type="button"
                          size="sm"
                          variant={hotel.isSelected ? 'default' : 'outline'}
                          disabled={selectingOptionId === hotel.id}
                          onClick={() => onSelectHotel(hotel.id!)}
                          className="h-7 px-2 text-xs"
                        >
                          {hotel.isSelected && (
                            <Check className="mr-1 size-3" />
                          )}
                          {hotel.isSelected ? 'Selected' : 'Use in budget'}
                        </Button>
                      )}
                  </div>
                  {hotel.description && (
                    <ItemDescription className="line-clamp-none">
                      {hotel.description}
                    </ItemDescription>
                  )}
                  <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                    {(hotel.area || hotel.address) && (
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="size-3" />
                        {hotel.address ?? hotel.area}
                      </span>
                    )}
                    {hotel.pricePerNight !== null ? (
                      <span className="text-foreground font-medium">
                        {formatResearchMoney(
                          hotel.pricePerNight,
                          hotel.currency
                        )}{' '}
                        / night
                        {hotel.priceScope !== 'per_room_per_night'
                          ? ` (${hotel.priceScope.replace(/_/g, ' ')})`
                          : ''}
                      </span>
                    ) : (
                      <span>
                        {hotel.priceNote ??
                          'Price unavailable — check live rates'}
                      </span>
                    )}
                    {hotel.taxesNote && <span>({hotel.taxesNote})</span>}
                    {hotel.rating !== null && (
                      <span className="inline-flex items-center gap-1">
                        <Star className="size-3" />
                        {hotel.rating}
                        {hotel.reviewCount
                          ? ` (${hotel.reviewCount} reviews)`
                          : ''}
                        {hotel.ratingSource ? ` · ${hotel.ratingSource}` : ''}
                      </span>
                    )}
                    {hotel.checkinDate && hotel.checkoutDate && (
                      <span>
                        {hotel.checkinDate} to {hotel.checkoutDate}
                      </span>
                    )}
                    {hotel.guests && (
                      <span>
                        {hotel.guests} guest{hotel.guests > 1 ? 's' : ''}
                        {hotel.rooms
                          ? `, ${hotel.rooms} room${hotel.rooms > 1 ? 's' : ''}`
                          : ''}
                      </span>
                    )}
                    {hotel.roomInfo && <span>{hotel.roomInfo}</span>}
                    {hotel.lastCheckedAt && (
                      <span>
                        Checked {formatResearchDate(hotel.lastCheckedAt)}
                      </span>
                    )}
                  </div>
                  {hotel.amenities && hotel.amenities.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {hotel.amenities.map((amenity) => (
                        <Badge
                          key={amenity}
                          variant="outline"
                          className="text-[10px] font-normal"
                        >
                          {amenity}
                        </Badge>
                      ))}
                    </div>
                  )}
                  <ExternalLinksBar
                    links={hotel.bookingLinks}
                    imageSearchUrl={
                      hotel.image?.imageSearchUrl ??
                      `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(
                        `${hotel.name} ${destination ?? ''}`.trim()
                      )}`
                    }
                    className="mt-2"
                  />
                </ItemContent>
              </Item>
            ))}
          </ItemGroup>
        </div>
      )}

      {accommodation.areas.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-foreground text-xs font-semibold">
            Recommended areas to stay
          </p>
          <ItemGroup className="gap-2">
            {accommodation.areas.map((area) => (
              <Item key={area.name} variant="outline" size="sm">
                <ItemMedia variant="icon">
                  <BedDouble />
                </ItemMedia>
                <ItemContent>
                  <ItemTitle>{area.name}</ItemTitle>
                  <ItemDescription className="line-clamp-none">
                    {area.description}
                  </ItemDescription>
                  {area.priceRange && (
                    <p className="text-muted-foreground text-xs">
                      {area.priceRange}
                    </p>
                  )}
                  {area.bestFor && (
                    <p className="text-muted-foreground text-xs">
                      Best for {area.bestFor}
                    </p>
                  )}
                  <ExternalLinksBar
                    links={area.bookingLinks}
                    className="mt-2"
                  />
                </ItemContent>
              </Item>
            ))}
          </ItemGroup>
        </div>
      )}
    </div>
  );
}

const PRACTICAL_FIELDS: Array<[keyof ResearchPracticalInfo, string]> = [
  ['visa', 'Visa and entry'],
  ['safety', 'Safety'],
  ['health', 'Health'],
  ['money', 'Money'],
  ['connectivity', 'Connectivity'],
  ['localCustoms', 'Local customs'],
  ['bestTimeToVisit', 'Best time to visit'],
  ['packing', 'What to pack'],
];

function PracticalInfo({ info }: { info: ResearchPracticalInfo }) {
  const entries = PRACTICAL_FIELDS.flatMap(([key, label]) => {
    const value = info[key];
    return typeof value === 'string' && value.trim() ? [{ label, value }] : [];
  });

  if (entries.length === 0) {
    return null;
  }

  return (
    <ItemGroup className="gap-2">
      {entries.map((entry) => (
        <Item key={entry.label} variant="outline" size="sm">
          <ItemContent>
            <ItemTitle>{entry.label}</ItemTitle>
            <ItemDescription className="line-clamp-none">
              {entry.value}
            </ItemDescription>
          </ItemContent>
        </Item>
      ))}
    </ItemGroup>
  );
}

function Sources({ sources }: { sources: ResearchSource[] }) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Sources</SectionTitle>
      <MessageSources sources={sources} defaultOpen={false} />
    </section>
  );
}

export function ResearchResults({
  result,
  onSelectBookingOption,
  selectingOptionId,
}: ResearchResultsProps) {
  const partialCategories = (result.categoryStatuses ?? []).filter(
    (c) => c.status === 'partial' || c.status === 'failed'
  );

  return (
    <Card className="w-full max-w-3xl">
      <CardHeader className="gap-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="text-accent" />
              Research for {result.destination}
            </CardTitle>
            <CardDescription className="mt-1.5 leading-6">
              {result.overview}
            </CardDescription>
          </div>
          <EntityImage
            image={result.destinationImage}
            alt={result.destination}
            compact
            className="h-20 w-32 shrink-0"
          />
        </div>
        {result.destinationImage?.imageSearchUrl && (
          <ExternalLinksBar
            imageSearchUrl={result.destinationImage.imageSearchUrl}
          />
        )}
      </CardHeader>

      <CardContent className="flex flex-col gap-6">
        {result.synthesisStatus === 'incomplete' && (
          <Alert className="w-full">
            <AlertTitle>Partial research results</AlertTitle>
            <AlertDescription>
              Some categories could not be synthesized because the AI provider
              was temporarily unavailable. Available evidence and sources are
              shown below.
            </AlertDescription>
          </Alert>
        )}

        {partialCategories.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {partialCategories.map((cat) => (
              <Badge
                key={cat.category}
                variant="outline"
                title={cat.message ?? undefined}
                className="text-xs capitalize"
              >
                {cat.category}:{' '}
                {cat.status === 'failed' ? 'unavailable' : 'search links only'}
              </Badge>
            ))}
          </div>
        )}

        {result.highlights.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {result.highlights.map((highlight) => (
              <Badge key={highlight} variant="secondary">
                {highlight}
              </Badge>
            ))}
          </div>
        )}

        {result.insights.length > 0 && (
          <section className="flex flex-col gap-2">
            <SectionTitle>Destination insights</SectionTitle>
            <ItemGroup className="gap-2">
              {result.insights.map((insight) => (
                <Item key={insight.title} variant="outline" size="sm">
                  <ItemMedia variant="icon">
                    <Info />
                  </ItemMedia>
                  <ItemContent>
                    <ItemTitle>{insight.title}</ItemTitle>
                    <ItemDescription className="line-clamp-none">
                      {insight.detail}
                    </ItemDescription>
                  </ItemContent>
                </Item>
              ))}
            </ItemGroup>
          </section>
        )}

        <Attractions
          attractions={result.attractions}
          destination={result.destination}
        />
        <LocalExperiences
          experiences={result.localExperiences}
          destination={result.destination}
        />
        <DayTrips
          dayTrips={result.dayTrips ?? []}
          destination={result.destination}
        />
        <Restaurants
          restaurants={result.restaurants ?? []}
          destination={result.destination}
        />
        <Budget
          budget={result.budget}
          selectionNote={result.bookingSelectionNote}
        />

        <Accordion defaultValue={['accommodation', 'transportation']}>
          <AccordionItem value="accommodation">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <BedDouble className="text-muted-foreground size-4" />
                Hotels and where to stay
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <Accommodation
                accommodation={result.accommodation}
                destination={result.destination}
                onSelectHotel={
                  onSelectBookingOption
                    ? (hotelId) => onSelectBookingOption({ hotelId })
                    : undefined
                }
                selectingOptionId={selectingOptionId}
              />
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="transportation">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <PlaneTakeoff className="text-muted-foreground size-4" />
                Flights, trains, transfers and getting around
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <Transportation
                transportation={result.transportation}
                onSelectRoute={
                  onSelectBookingOption
                    ? (routeId) => onSelectBookingOption({ routeId })
                    : undefined
                }
                selectingOptionId={selectingOptionId}
              />
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="practical-info">
            <AccordionTrigger>
              <span className="flex items-center gap-2">
                <Info className="text-muted-foreground size-4" />
                Practical information
              </span>
            </AccordionTrigger>
            <AccordionContent>
              <PracticalInfo info={result.practicalInfo} />
            </AccordionContent>
          </AccordionItem>
        </Accordion>

        <Sources sources={result.sources} />

        <p className="text-muted-foreground text-xs">
          {result.pricingDisclaimer}
        </p>
      </CardContent>
    </Card>
  );
}

export {
  Accommodation as ResearchAccommodation,
  Attractions as ResearchAttractions,
  Budget as ResearchBudgetSummary,
  DayTrips as ResearchDayTrips,
  LocalExperiences as ResearchLocalExperiences,
  PracticalInfo as ResearchPracticalInfo,
  Restaurants as ResearchRestaurants,
  Sources as ResearchSources,
  Transportation as ResearchTransportation,
};
