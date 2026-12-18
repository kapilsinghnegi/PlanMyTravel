'use client';

import { useMemo } from 'react';
import type {
  AccommodationTierSummary,
  AttractionSelectionStatus,
  AttractionUserState,
  BudgetFitStatus,
  CategoryResearchStatus,
  EvidenceRef,
  ResearchAccommodation,
  ResearchAttraction,
  ResearchBudget,
  ResearchDayTrip,
  ResearchHotelOption,
  ResearchLocalExperience,
  ResearchPracticalInfo,
  ResearchRestaurant,
  ResearchResult,
  ResearchSource,
  ResearchTransportation,
  RoadRoutingMetadata,
} from '@/features/trip-creation/types/trip-profile';
import {
  feasibilityStatusLabel,
  formatPriceSourceLabel,
  formatPricingBasisLabel,
  formatResearchDate,
  formatResearchMoney,
  priceStatusLabel,
  routeSupportStatusLabel,
  scheduleStatusLabel,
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
  AlertTriangle,
  BedDouble,
  Car,
  Check,
  Clock,
  Compass,
  Info,
  MapPin,
  PlaneTakeoff,
  RefreshCw,
  Sparkles,
  Star,
  TrainFront,
  Utensils,
  Wallet,
  X,
} from 'lucide-react';
import { ConfidenceBadge, EntityImage, ExternalLinksBar } from './entity-image';
import {
  buildSourceContext,
  EntityCitations,
  type SourceContext,
} from './inline-citation';

function useResolvedSourceContext(
  sourceContext?: SourceContext,
  sources?: ResearchSource[]
): SourceContext {
  return useMemo(
    () => sourceContext ?? buildSourceContext(sources ?? []),
    [sourceContext, sources]
  );
}

interface ResearchResultsProps {
  result: ResearchResult;
  onSelectBookingOption?: (selection: {
    hotelId?: string;
    routeId?: string;
  }) => void;
  selectingOptionId?: string | null;
  onRetryCategory?: (category: string) => void;
  retryingCategory?: string | null;
  activeJobCategories?: string[];
  isRefreshing?: boolean;
  onExploreAttractions?: () => void;
}

const CATEGORY_DISPLAY_LABELS: Record<string, string> = {
  insights: 'Overview & insights',
  attractions: 'Attractions',
  accommodation: 'Accommodation',
  transportation: 'Transportation',
  practical_info: 'Practical info',
  pricing: 'Budget & pricing',
  images: 'Photos',
  flights: 'Flights',
  trains: 'Trains',
  transfers: 'Transfers',
};

function categoryLabel(category: string): string {
  return CATEGORY_DISPLAY_LABELS[category] ?? category.replace(/_/g, ' ');
}

interface AttractionSelectionControlsProps {
  id: string;
  name: string;
  category?: string | null;
  selectionState?: AttractionUserState;
  onUpdateSelection?: (payload: {
    attraction_id: string;
    name: string;
    category?: string | null;
    state: AttractionUserState;
  }) => void;
  updating?: boolean;
}

function AttractionSelectionControls({
  id,
  name,
  category,
  selectionState,
  onUpdateSelection,
  updating,
}: AttractionSelectionControlsProps) {
  if (!onUpdateSelection) {
    return null;
  }

  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5">
      <Button
        type="button"
        size="sm"
        variant={selectionState === 'must_visit' ? 'default' : 'outline'}
        disabled={updating}
        onClick={() =>
          onUpdateSelection({
            attraction_id: id,
            name,
            category,
            state:
              selectionState === 'must_visit' ? 'recommended' : 'must_visit',
          })
        }
        className="h-7 px-2 text-xs"
      >
        <Star className="mr-1 size-3" />
        Must visit
      </Button>
      <Button
        type="button"
        size="sm"
        variant={selectionState === 'selected' ? 'secondary' : 'outline'}
        disabled={updating}
        onClick={() =>
          onUpdateSelection({
            attraction_id: id,
            name,
            category,
            state: selectionState === 'selected' ? 'recommended' : 'selected',
          })
        }
        className="h-7 px-2 text-xs"
      >
        <Check className="mr-1 size-3" />
        Include
      </Button>
      <Button
        type="button"
        size="sm"
        variant={selectionState === 'excluded' ? 'destructive' : 'ghost'}
        disabled={updating}
        onClick={() =>
          onUpdateSelection({
            attraction_id: id,
            name,
            category,
            state: selectionState === 'excluded' ? 'recommended' : 'excluded',
          })
        }
        className="h-7 px-2 text-xs"
      >
        <X className="mr-1 size-3" />
        {selectionState === 'excluded' ? 'Skipped' : 'Skip'}
      </Button>
    </div>
  );
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h3 className="text-foreground text-sm font-semibold">{children}</h3>;
}

function Attractions({
  attractions,
  destination,
  showEmptyAlert = false,
  onRetryAttractions,
  retryingAttractions = false,
  onExploreAttractions,
  selectionsById,
  onUpdateSelection,
  updatingAttractionId,
  sourceContext,
  sources,
}: {
  attractions: ResearchAttraction[];
  destination?: string;
  showEmptyAlert?: boolean;
  onRetryAttractions?: () => void;
  retryingAttractions?: boolean;
  onExploreAttractions?: () => void;
  selectionsById?: Record<string, AttractionSelectionStatus>;
  onUpdateSelection?: (payload: {
    attraction_id: string;
    name: string;
    category?: string | null;
    state: AttractionUserState;
  }) => void;
  updatingAttractionId?: string | null;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
  if (attractions.length === 0) {
    if (!showEmptyAlert) {
      return null;
    }
    return (
      <section className="flex flex-col gap-2">
        <SectionTitle>Attractions and landmarks</SectionTitle>
        <Alert className="w-full">
          <AlertTriangle className="size-4" />
          <AlertTitle>Attractions need attention</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              No verified attractions were discovered in this run yet.
            </span>
            {onRetryAttractions && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={retryingAttractions}
                onClick={onRetryAttractions}
              >
                <RefreshCw
                  className={`mr-1.5 size-3.5 ${
                    retryingAttractions ? 'animate-spin' : ''
                  }`}
                />
                {retryingAttractions
                  ? 'Finding attractions...'
                  : 'Retry attractions'}
              </Button>
            )}
          </AlertDescription>
        </Alert>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle>Attractions and landmarks</SectionTitle>
        {onExploreAttractions && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={onExploreAttractions}
            className="h-7 px-2 text-xs"
          >
            <Compass className="mr-1 size-3.5" />
            Explore attractions
          </Button>
        )}
      </div>
      <ItemGroup className="gap-2">
        {attractions.map((attraction) => {
          const itemId = attraction.id ?? attraction.name;
          const selection = selectionsById?.[itemId];
          return (
            <Item key={itemId} variant="outline" className="items-start gap-3">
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
                  {selection?.state === 'must_visit' && (
                    <Badge variant="default">Must visit</Badge>
                  )}
                  {selection?.state === 'selected' && (
                    <Badge variant="secondary">Included</Badge>
                  )}
                  {selection?.state === 'excluded' && (
                    <Badge variant="outline">Skipped</Badge>
                  )}
                  <ConfidenceBadge confidence={attraction.confidenceStatus} />
                  <EntityCitations
                    evidenceRefs={attraction.evidenceRefs}
                    sourceIds={attraction.sourceIds}
                    sourceMap={ctx.sourceMap}
                    citationNumberById={ctx.citationNumberById}
                    sourceByNumber={ctx.sourceByNumber}
                  />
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
                <AttractionSelectionControls
                  id={itemId}
                  name={attraction.name}
                  category={attraction.category}
                  selectionState={selection?.state}
                  onUpdateSelection={onUpdateSelection}
                  updating={updatingAttractionId === itemId}
                />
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
          );
        })}
      </ItemGroup>
    </section>
  );
}

function LocalExperiences({
  experiences,
  destination,
  sourceContext,
  sources,
}: {
  experiences: ResearchLocalExperience[];
  destination?: string;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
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
                <EntityCitations
                  evidenceRefs={experience.evidenceRefs}
                  sourceIds={experience.sourceIds}
                  sourceMap={ctx.sourceMap}
                  citationNumberById={ctx.citationNumberById}
                  sourceByNumber={ctx.sourceByNumber}
                />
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
  sourceContext,
  sources,
}: {
  dayTrips: ResearchDayTrip[];
  destination?: string;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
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
                <EntityCitations
                  evidenceRefs={trip.evidenceRefs}
                  sourceIds={trip.sourceIds}
                  sourceMap={ctx.sourceMap}
                  citationNumberById={ctx.citationNumberById}
                  sourceByNumber={ctx.sourceByNumber}
                />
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
  sourceContext,
  sources,
}: {
  restaurants: ResearchRestaurant[];
  destination?: string;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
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
                {rest.priceTier && rest.priceTier !== 'unknown' && (
                  <Badge variant="secondary" className="text-[10px] capitalize">
                    {rest.priceTier}
                  </Badge>
                )}
                {rest.affordabilityStatus &&
                  rest.affordabilityStatus !== 'unverified' && (
                    <Badge
                      variant={
                        rest.affordabilityStatus === 'within_budget'
                          ? 'secondary'
                          : 'destructive'
                      }
                      className="text-[10px]"
                    >
                      {rest.affordabilityStatus === 'within_budget'
                        ? 'Within budget'
                        : 'Above budget'}
                    </Badge>
                  )}
                {(rest.dietaryTags ?? []).map((tag) => (
                  <Badge
                    key={tag}
                    variant="outline"
                    className="text-[10px] capitalize"
                  >
                    {tag}
                  </Badge>
                ))}
                <ConfidenceBadge confidence={rest.confidenceStatus} />
                <EntityCitations
                  evidenceRefs={rest.evidenceRefs}
                  sourceIds={rest.sourceIds}
                  sourceMap={ctx.sourceMap}
                  citationNumberById={ctx.citationNumberById}
                  sourceByNumber={ctx.sourceByNumber}
                />
              </div>
              <ItemDescription className="line-clamp-none">
                {rest.description}
              </ItemDescription>
              <div className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                {(rest.area || rest.geographicZone) && (
                  <span className="inline-flex items-center gap-1 capitalize">
                    <MapPin className="size-3" />
                    {rest.area ?? rest.geographicZone}
                  </span>
                )}
                {rest.openingHours ? (
                  <span>Hours: {rest.openingHours}</span>
                ) : (
                  <span>Hours unverified</span>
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
                informationalLinks={rest.informationalLinks}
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

function budgetFitLabel(fit?: BudgetFitStatus | null): string {
  switch (fit) {
    case 'within_budget':
      return 'Within budget';
    case 'estimated_within_budget':
      return 'Estimated within budget (partial/indicative)';
    case 'near_budget':
      return 'Near budget';
    case 'over_budget':
      return 'Over budget';
    case 'conversion_unavailable':
      return 'Currency conversion unavailable';
    case 'stale_fx':
      return 'Stale exchange rate (>5 days)';
    case 'incomplete_estimate':
      return 'Incomplete estimate';
    default:
      return 'Insufficient pricing evidence';
  }
}

function budgetFitVariant(
  fit?: BudgetFitStatus | null
): 'secondary' | 'destructive' | 'outline' {
  if (fit === 'within_budget') return 'secondary';
  if (fit === 'over_budget') return 'destructive';
  return 'outline';
}

function formatMoneyRange(
  min?: number | null,
  max?: number | null,
  currency?: string | null
): string | null {
  if (min === null || min === undefined) return null;
  const lo = formatResearchMoney(min, currency ?? null);
  if (!lo) return null;
  if (max === null || max === undefined || Math.abs(max - min) < 1) {
    return lo;
  }
  const hi = formatResearchMoney(max, currency ?? null);
  return hi ? `${lo} - ${hi}` : lo;
}

function Budget({
  budget,
  selectionNote,
  sourceContext,
  sources,
}: {
  budget: ResearchBudget;
  selectionNote?: string | null;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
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
  const accEstimate = formatMoneyRange(
    budget.accommodationEstimateMin ?? budget.accommodationEstimate,
    budget.accommodationEstimateMax ?? budget.accommodationEstimate,
    budget.currency
  );
  const remaining =
    budget.remainingBudget !== null && budget.remainingBudget !== undefined
      ? formatResearchMoney(budget.remainingBudget, budget.currency)
      : null;
  const shortfall =
    budget.shortfallAmount !== null &&
    budget.shortfallAmount !== undefined &&
    budget.shortfallAmount > 0
      ? formatResearchMoney(budget.shortfallAmount, budget.currency)
      : null;
  const effectiveFit: BudgetFitStatus =
    budget.budgetFit ??
    (budget.withinBudget === true
      ? 'within_budget'
      : budget.withinBudget === false
        ? 'over_budget'
        : total
          ? 'incomplete_estimate'
          : 'insufficient_evidence');
  const isIncomplete = budget.completenessStatus === 'incomplete';

  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle>Estimated budget</SectionTitle>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={budgetFitVariant(effectiveFit)} className="text-xs">
            {budgetFitLabel(effectiveFit)}
          </Badge>
          {budget.completenessStatus && (
            <Badge variant="outline" className="text-xs">
              {budget.completenessStatus === 'complete'
                ? 'All core categories included'
                : budget.completenessStatus === 'partial'
                  ? 'Partial estimate'
                  : 'Incomplete estimate'}
            </Badge>
          )}
        </div>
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
            <ItemTitle>
              {isIncomplete
                ? 'Estimated total trip cost (incomplete)'
                : 'Estimated total trip cost'}
            </ItemTitle>
            <ItemDescription className="text-foreground text-base font-semibold">
              {total ?? 'Insufficient pricing evidence'}
            </ItemDescription>
            {perPerson && (
              <p className="text-muted-foreground text-xs">
                Per-person equivalent (informational): {perPerson}
                {budget.travellers && budget.travellers > 1
                  ? ` across ${budget.travellers} travellers`
                  : ''}
              </p>
            )}
            {((budget.verifiedSubtotal != null &&
              budget.verifiedSubtotal > 0) ||
              (budget.estimatedSubtotal != null &&
                budget.estimatedSubtotal > 0)) && (
              <p className="text-muted-foreground text-[11px]">
                {budget.verifiedSubtotal != null &&
                  budget.verifiedSubtotal > 0 &&
                  `Verified: ${formatResearchMoney(budget.verifiedSubtotal, budget.currency)}`}
                {budget.verifiedSubtotal != null &&
                  budget.verifiedSubtotal > 0 &&
                  budget.estimatedSubtotal != null &&
                  budget.estimatedSubtotal > 0 &&
                  ' · '}
                {budget.estimatedSubtotal != null &&
                  budget.estimatedSubtotal > 0 &&
                  `Estimated: ${formatResearchMoney(budget.estimatedSubtotal, budget.currency)}`}
              </p>
            )}
          </ItemContent>
        </Item>

        <Item variant="muted">
          <ItemMedia variant="icon">
            <BedDouble />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Total trip budget &amp; stay cost</ItemTitle>
            <ItemDescription className="text-foreground text-sm font-semibold">
              {stated ? `Total trip budget: ${stated}` : 'No target budget set'}
            </ItemDescription>
            <p className="text-muted-foreground text-xs">
              Estimated accommodation cost: {accEstimate ?? 'Not verified'}
              {budget.nights && budget.rooms
                ? ` (${budget.nights} night${budget.nights > 1 ? 's' : ''}, ${budget.rooms} room${budget.rooms > 1 ? 's' : ''})`
                : ''}
            </p>
            {remaining && effectiveFit !== 'over_budget' && (
              <p className="text-muted-foreground text-xs">
                Remaining budget: {remaining}
              </p>
            )}
            {shortfall && effectiveFit === 'over_budget' && (
              <p className="text-destructive text-xs font-medium">
                Budget shortfall: {shortfall} above your total budget
              </p>
            )}
          </ItemContent>
        </Item>
      </div>

      {budget.budgetFitExplanation && (
        <p className="text-muted-foreground text-xs leading-relaxed">
          {budget.budgetFitExplanation}
        </p>
      )}

      {budget.unconvertedCategories &&
        budget.unconvertedCategories.length > 0 && (
          <Alert>
            <AlertTitle>Unconverted currency categories</AlertTitle>
            <AlertDescription className="text-xs">
              Live exchange rates were unavailable for:{' '}
              {budget.unconvertedCategories.join(', ')}. Their original currency
              amounts are shown below and excluded from the{' '}
              {budget.currency ?? 'trip'} total.
            </AlertDescription>
          </Alert>
        )}

      {budget.hasStaleFx && (
        <Alert>
          <AlertTitle>Stale exchange rate detected</AlertTitle>
          <AlertDescription className="text-xs">
            One or more FX conversions used reference rates older than 5 days.
            Confirm live conversion rates before booking.
          </AlertDescription>
        </Alert>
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

      {budget.breakdown.length > 0 ? (
        <ItemGroup className="gap-2">
          {budget.breakdown.map((item) => {
            const basisLabel = formatPricingBasisLabel(
              item.pricingBasis ?? item.scope
            );
            const sourceLabel = formatPriceSourceLabel(item.priceSource);
            const targetCurr = item.currency ?? budget.currency;
            const origMoney =
              item.originalAmount != null && item.originalCurrency
                ? formatResearchMoney(
                    item.originalAmount,
                    item.originalCurrency
                  )
                : null;
            const hasDistinctOriginal =
              Boolean(origMoney) &&
              Boolean(item.originalCurrency) &&
              item.originalCurrency !== targetCurr;
            const isFxUnavailable = item.conversionStatus === 'unavailable';
            const amountText = item.isMissing
              ? 'Unverified'
              : isFxUnavailable && origMoney
                ? `${origMoney} (FX unavailable)`
                : (formatMoneyRange(
                    item.amountMin ?? item.amount,
                    item.amountMax ?? item.amount,
                    targetCurr
                  ) ?? '—');
            return (
              <Item key={item.category} variant="outline" size="sm">
                <ItemContent>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <ItemTitle>{item.category}</ItemTitle>
                    {basisLabel && !item.isMissing && (
                      <Badge
                        variant="outline"
                        className="text-[10px] font-normal"
                      >
                        {basisLabel}
                      </Badge>
                    )}
                    {sourceLabel && (
                      <Badge
                        variant="secondary"
                        className="text-[10px] font-normal"
                      >
                        {sourceLabel}
                      </Badge>
                    )}
                    {item.conversionStatus === 'stale' && (
                      <Badge
                        variant="outline"
                        className="text-[10px] font-normal"
                      >
                        Stale FX
                      </Badge>
                    )}
                    <EntityCitations
                      evidenceRefs={item.evidenceRefs}
                      sourceIds={item.sourceIds}
                      sourceMap={ctx.sourceMap}
                      citationNumberById={ctx.citationNumberById}
                      sourceByNumber={ctx.sourceByNumber}
                    />
                  </div>
                  {item.calculationLabel && !item.isMissing && (
                    <ItemDescription className="text-foreground/85 font-medium">
                      {item.calculationLabel}
                    </ItemDescription>
                  )}
                  {item.assumptionNote && (
                    <ItemDescription>{item.assumptionNote}</ItemDescription>
                  )}
                  {item.note && <ItemDescription>{item.note}</ItemDescription>}
                </ItemContent>
                <div className="text-right">
                  <span className="text-sm font-medium">
                    {hasDistinctOriginal && !isFxUnavailable
                      ? `~${amountText}`
                      : amountText}
                  </span>
                  {hasDistinctOriginal && !isFxUnavailable && (
                    <p className="text-muted-foreground text-[11px]">
                      Orig: {origMoney}
                      {item.fxRateDate ? ` · FX ${item.fxRateDate}` : ''}
                    </p>
                  )}
                </div>
              </Item>
            );
          })}
        </ItemGroup>
      ) : (
        <Alert>
          <AlertTitle>Insufficient pricing evidence</AlertTitle>
          <AlertDescription className="text-xs">
            Reliable category pricing could not be verified yet. Use external
            comparison links in Accommodation and Transportation or retry Budget
            &amp; pricing.
          </AlertDescription>
        </Alert>
      )}

      {budget.fxDisclaimer && (
        <p className="text-muted-foreground text-[11px]">
          {budget.fxDisclaimer}
        </p>
      )}

      {budget.adjustmentSuggestions &&
        budget.adjustmentSuggestions.length > 0 && (
          <div className="bg-muted/40 rounded-md p-3 text-xs">
            <p className="text-foreground font-medium">
              Practical budget adjustments
            </p>
            <ul className="text-muted-foreground mt-1 list-disc space-y-1 pl-4">
              {budget.adjustmentSuggestions.map((tip) => (
                <li key={tip}>{tip}</li>
              ))}
            </ul>
          </div>
        )}

      {budget.assumptions && budget.assumptions.length > 0 && (
        <p className="text-muted-foreground text-[11px]">
          Assumptions: {budget.assumptions.join(' · ')}
        </p>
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

function reliabilityBadgeClass(status?: string | null): string {
  switch (status) {
    case 'feasible':
    case 'supported':
    case 'verified':
      return 'border-accent/20 bg-accent/10 text-accent';
    case 'infeasible':
    case 'unavailable':
      return 'border-destructive/30 bg-destructive/10 text-destructive';
    case 'multimodal_required':
    case 'seasonal_or_conditional':
    case 'unverified':
      return 'border-border bg-muted text-foreground';
    default:
      return 'border-border text-muted-foreground';
  }
}

function formatRoadDistance(routing: RoadRoutingMetadata): string {
  const unit = routing.distanceUnit.toLowerCase();
  if (unit === 'meters') {
    return routing.estimatedDistance >= 1000
      ? `${(routing.estimatedDistance / 1000).toFixed(1)} km`
      : `${Math.round(routing.estimatedDistance)} m`;
  }
  return `${routing.estimatedDistance.toLocaleString()} ${routing.distanceUnit}`;
}

function formatRoadDuration(routing: RoadRoutingMetadata): string {
  const unit = routing.durationUnit.toLowerCase();
  const minutes =
    unit === 'seconds'
      ? Math.round(routing.estimatedDuration / 60)
      : unit === 'hours'
        ? Math.round(routing.estimatedDuration * 60)
        : Math.round(routing.estimatedDuration);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  return remaining > 0 ? `${hours} h ${remaining} min` : `${hours} h`;
}

function RoadRoutingNote({
  routing,
  compact = false,
}: {
  routing: RoadRoutingMetadata;
  compact?: boolean;
}) {
  return (
    <div className={compact ? 'mt-0.5' : 'mt-2'}>
      <p className="text-muted-foreground text-[11px]">
        Road estimate: {formatRoadDistance(routing)} ·{' '}
        {formatRoadDuration(routing)}
        {routing.reliability ? ` · ${routing.reliability}` : ''}
      </p>
      {routing.caveats.length > 0 && (
        <ul className="text-muted-foreground list-disc space-y-0.5 pl-4 text-[11px]">
          {routing.caveats.map((caveat) => (
            <li key={caveat}>{caveat}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RouteGroup({
  title,
  routes,
  icon,
  onSelectRoute,
  selectingOptionId,
  sourceContext,
}: {
  title: string;
  routes: NonNullable<ResearchTransportation['routes']>;
  icon: React.ReactNode;
  onSelectRoute?: (routeId: string) => void;
  selectingOptionId?: string | null;
  sourceContext?: SourceContext;
}) {
  const ctx = useResolvedSourceContext(sourceContext);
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
          const feasibility = feasibilityStatusLabel(route.feasibilityStatus);
          const routeSupport = routeSupportStatusLabel(
            route.routeSupportStatus
          );
          const schedule = scheduleStatusLabel(route.scheduleStatus);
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
                    {feasibility && (
                      <Badge
                        variant="outline"
                        className={`text-[10px] font-normal ${reliabilityBadgeClass(
                          route.feasibilityStatus
                        )}`}
                      >
                        {feasibility}
                      </Badge>
                    )}
                    {routeSupport && (
                      <Badge
                        variant="outline"
                        className={`text-[10px] font-normal ${reliabilityBadgeClass(
                          route.routeSupportStatus
                        )}`}
                      >
                        {routeSupport}
                      </Badge>
                    )}
                    {schedule && (
                      <Badge
                        variant="outline"
                        className={`text-[10px] font-normal ${reliabilityBadgeClass(
                          route.scheduleStatus
                        )}`}
                      >
                        {schedule}
                      </Badge>
                    )}
                    <ConfidenceBadge confidence={route.confidenceStatus} />
                    <EntityCitations
                      evidenceRefs={route.evidenceRefs}
                      sourceIds={route.sourceIds}
                      sourceMap={ctx.sourceMap}
                      citationNumberById={ctx.citationNumberById}
                      sourceByNumber={ctx.sourceByNumber}
                    />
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
                {route.feasibilityNote && (
                  <p className="text-muted-foreground mt-1 text-[11px]">
                    {route.feasibilityNote}
                  </p>
                )}
                {route.roadRouting && (
                  <RoadRoutingNote routing={route.roadRouting} />
                )}
                {route.segments && route.segments.length > 0 && (
                  <div className="border-border mt-2 space-y-1.5 rounded-md border p-2">
                    <p className="text-foreground text-[11px] font-semibold">
                      Journey segments
                    </p>
                    {route.segments.map((segment, segIdx) => {
                      const segmentSchedule = scheduleStatusLabel(
                        segment.scheduleStatus
                      );
                      const segmentDetails = [
                        segment.operator,
                        segment.durationNote,
                        segment.transferDetails,
                        segmentSchedule,
                      ].filter(Boolean);
                      return (
                        <div
                          key={`${segment.mode}-${segIdx}`}
                          className="text-[11px]"
                        >
                          <p className="text-foreground font-medium capitalize">
                            {segment.mode}
                            {segment.origin && segment.destination
                              ? `: ${segment.origin} → ${segment.destination}`
                              : ''}
                          </p>
                          {segmentDetails.length > 0 && (
                            <p className="text-muted-foreground">
                              {segmentDetails.join(' · ')}
                            </p>
                          )}
                          {segment.roadRouting && (
                            <RoadRoutingNote
                              routing={segment.roadRouting}
                              compact
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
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
  sourceContext,
  sources,
}: {
  transportation: ResearchTransportation;
  onSelectRoute?: (routeId: string) => void;
  selectingOptionId?: string | null;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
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
        sourceContext={ctx}
      />
      <RouteGroup
        title="Trains & rail"
        routes={trainRoutes}
        icon={<TrainFront />}
        onSelectRoute={onSelectRoute}
        selectingOptionId={selectingOptionId}
        sourceContext={ctx}
      />
      <RouteGroup
        title="Buses & intercity routes"
        routes={otherRoutes}
        icon={<Compass />}
        onSelectRoute={onSelectRoute}
        selectingOptionId={selectingOptionId}
        sourceContext={ctx}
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
                    <EntityCitations
                      evidenceRefs={tr.evidenceRefs}
                      sourceIds={tr.sourceIds}
                      sourceMap={ctx.sourceMap}
                      citationNumberById={ctx.citationNumberById}
                      sourceByNumber={ctx.sourceByNumber}
                    />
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
          {transportation.options.map((option) => {
            console.log(option);
            const optionFeasibility = feasibilityStatusLabel(
              option.feasibilityStatus
            );
            return (
              <Item key={option.description} variant="outline" size="sm">
                <ItemMedia variant="icon">
                  <Compass />
                </ItemMedia>
                <ItemContent>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <ItemTitle className="capitalize">{option.mode}</ItemTitle>
                    {optionFeasibility && (
                      <Badge
                        variant="outline"
                        className={`text-[10px] font-normal ${reliabilityBadgeClass(
                          option.feasibilityStatus
                        )}`}
                      >
                        {optionFeasibility}
                      </Badge>
                    )}
                  </div>
                  <ItemDescription className="line-clamp-none">
                    {option.description}
                  </ItemDescription>
                  {option.feasibilityNote && (
                    <p className="text-muted-foreground text-xs">
                      {option.feasibilityNote}
                    </p>
                  )}
                  {option.costEstimate && (
                    <p className="text-muted-foreground text-xs">
                      {option.costEstimate}
                    </p>
                  )}
                  {option.tips && (
                    <p className="text-muted-foreground text-xs">
                      {option.tips}
                    </p>
                  )}
                </ItemContent>
              </Item>
            );
          })}
        </ItemGroup>
      )}
    </div>
  );
}

function HotelCard({
  hotel,
  destination,
  onSelectHotel,
  selectingOptionId,
  sourceContext,
}: {
  hotel: ResearchHotelOption;
  destination?: string;
  onSelectHotel?: (hotelId: string) => void;
  selectingOptionId?: string | null;
  sourceContext?: SourceContext;
}) {
  const ctx = useResolvedSourceContext(sourceContext);
  const nightlyRange = formatMoneyRange(
    hotel.priceRangeMin ?? hotel.pricePerNight,
    hotel.priceRangeMax ?? hotel.pricePerNight,
    hotel.currency
  );
  const stayRange = formatMoneyRange(
    hotel.totalStayPriceMin ?? hotel.totalStayPrice,
    hotel.totalStayPriceMax ?? hotel.totalStayPrice,
    hotel.currency
  );
  const unitLabel = formatPricingBasisLabel(
    hotel.pricingUnit ?? hotel.priceScope
  );

  return (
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
            {hotel.isSelected && (
              <Badge variant="default" className="text-[10px]">
                Selected stay
              </Badge>
            )}
            <Badge variant="outline" className="text-[10px] capitalize">
              {hotel.accommodationType}
            </Badge>
            {hotel.recommendationLabel && (
              <Badge variant="secondary" className="text-[10px]">
                {hotel.recommendationLabel}
              </Badge>
            )}
            {hotel.budgetFit && (
              <Badge
                variant={budgetFitVariant(hotel.budgetFit)}
                className="text-[10px]"
              >
                {budgetFitLabel(hotel.budgetFit)}
              </Badge>
            )}
            {hotel.priceStatus && (
              <Badge variant="outline" className="text-[10px] font-normal">
                {priceStatusLabel(hotel.priceStatus)}
              </Badge>
            )}
            <ConfidenceBadge confidence={hotel.confidenceStatus} />
            <EntityCitations
              evidenceRefs={hotel.evidenceRefs}
              sourceIds={hotel.sourceIds}
              sourceMap={ctx.sourceMap}
              citationNumberById={ctx.citationNumberById}
              sourceByNumber={ctx.sourceByNumber}
            />
          </div>
          {onSelectHotel && hotel.id && hotel.pricePerNight !== null && (
            <Button
              type="button"
              size="sm"
              variant={hotel.isSelected ? 'default' : 'outline'}
              disabled={selectingOptionId === hotel.id}
              onClick={() => onSelectHotel(hotel.id!)}
              className="h-7 px-2 text-xs"
            >
              {hotel.isSelected && <Check className="mr-1 size-3" />}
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
            <span className="inline-flex items-center gap-1 capitalize">
              <MapPin className="size-3" />
              {hotel.address ?? hotel.area}
            </span>
          )}
          {nightlyRange ? (
            <span className="text-foreground font-medium">
              {nightlyRange} / night
              {hotel.isStartingPrice ? ' (from)' : ''}
              {unitLabel ? ` · ${unitLabel}` : ''}
            </span>
          ) : (
            <span>
              {hotel.priceNote ?? 'Price unavailable — check live rates'}
            </span>
          )}
          {stayRange && (
            <span className="text-foreground/90 font-medium">
              Est. stay total: {stayRange}
              {hotel.nights
                ? ` (${hotel.nights} night${hotel.nights > 1 ? 's' : ''}${hotel.rooms ? `, ${hotel.rooms} room${hotel.rooms > 1 ? 's' : ''}` : ''})`
                : ''}
            </span>
          )}
          {hotel.taxesNote && <span>({hotel.taxesNote})</span>}
          {hotel.rating !== null && (
            <span className="inline-flex items-center gap-1">
              <Star className="size-3" />
              {hotel.rating}
              {hotel.reviewCount ? ` (${hotel.reviewCount} reviews)` : ''}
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
          {hotel.sourceName && <span>Source: {hotel.sourceName}</span>}
          {hotel.lastCheckedAt && (
            <span>Checked {formatResearchDate(hotel.lastCheckedAt)}</span>
          )}
        </div>
        {hotel.budgetFitNote && (
          <p className="text-muted-foreground mt-1 text-[11px]">
            {hotel.budgetFitNote}
          </p>
        )}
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
  );
}

const DEFAULT_TIERS: Array<{
  tier: 'budget' | 'midrange' | 'premium';
  label: string;
}> = [
  { tier: 'budget', label: 'Budget' },
  { tier: 'midrange', label: 'Midrange' },
  { tier: 'premium', label: 'Premium' },
];

function Accommodation({
  accommodation,
  destination,
  onSelectHotel,
  selectingOptionId,
  sourceContext,
  sources,
}: {
  accommodation: ResearchAccommodation;
  destination?: string;
  onSelectHotel?: (hotelId: string) => void;
  selectingOptionId?: string | null;
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
  const hotels = accommodation.hotels ?? [];
  const tierSummaries: AccommodationTierSummary[] =
    accommodation.tiers && accommodation.tiers.length > 0
      ? accommodation.tiers
      : DEFAULT_TIERS.map(({ tier, label }) => {
          const matched = hotels.filter((h) => (h.tier ?? 'midrange') === tier);
          return {
            tier,
            label,
            nights: matched[0]?.nights ?? 1,
            rooms: matched[0]?.rooms ?? 1,
            guests: matched[0]?.guests ?? 1,
            priceStatus:
              matched.length > 0 ? 'estimated' : ('unavailable' as const),
            confidenceStatus:
              matched.length > 0 ? 'estimated' : ('unknown' as const),
            optionCount: matched.length,
            isRecommendedTier: accommodation.recommendedTier === tier,
            budgetFit:
              matched.length > 0
                ? 'incomplete_estimate'
                : ('insufficient_evidence' as const),
            isEstimated: true,
            explanation:
              matched.length > 0
                ? `${matched.length} ${label.toLowerCase()} option(s) retrieved.`
                : `No verified ${label.toLowerCase()} options retrieved for ${destination ?? 'this destination'}.`,
            assumptions: [],
            bookingLinks: [],
          };
        });

  return (
    <div className="flex flex-col gap-4">
      <p className="text-muted-foreground leading-6">
        {accommodation.overview}
      </p>

      {accommodation.tierRecommendationReason && (
        <Alert>
          <Sparkles className="size-4" />
          <AlertTitle className="text-xs font-semibold">
            {accommodation.recommendedTier
              ? `Recommended tier: ${accommodation.recommendedTier.charAt(0).toUpperCase() + accommodation.recommendedTier.slice(1)}`
              : 'Stay recommendation'}
          </AlertTitle>
          <AlertDescription className="text-xs">
            {accommodation.tierRecommendationReason}
          </AlertDescription>
        </Alert>
      )}

      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-foreground text-xs font-semibold">
            Accommodation tiers (Budget · Midrange · Premium)
          </p>
          <span className="text-muted-foreground text-[11px]">
            External links open provider sites to confirm live inventory
          </span>
        </div>

        {tierSummaries.map((tierSummary) => {
          const tierHotels = hotels.filter(
            (h) => (h.tier ?? 'midrange') === tierSummary.tier
          );
          const nightlyText = formatMoneyRange(
            tierSummary.nightlyMin,
            tierSummary.nightlyMax,
            tierSummary.currency
          );
          const stayText = formatMoneyRange(
            tierSummary.totalStayMin,
            tierSummary.totalStayMax,
            tierSummary.currency
          );

          return (
            <Card
              key={tierSummary.tier}
              className={
                tierSummary.isRecommendedTier
                  ? 'border-primary/50 bg-muted/20 shadow-none'
                  : 'shadow-none'
              }
            >
              <CardHeader className="pb-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <CardTitle className="text-sm">
                      {tierSummary.label}
                    </CardTitle>
                    {tierSummary.isRecommendedTier && (
                      <Badge variant="default" className="text-[10px]">
                        Recommended
                      </Badge>
                    )}
                    <Badge
                      variant={budgetFitVariant(tierSummary.budgetFit)}
                      className="text-[10px]"
                    >
                      {budgetFitLabel(tierSummary.budgetFit)}
                    </Badge>
                    <Badge
                      variant="outline"
                      className="text-[10px] font-normal"
                    >
                      {priceStatusLabel(tierSummary.priceStatus)}
                    </Badge>
                    <ConfidenceBadge
                      confidence={tierSummary.confidenceStatus}
                    />
                  </div>
                  <div className="text-right text-xs">
                    <p className="text-foreground font-semibold">
                      {nightlyText
                        ? `${nightlyText} / room / night`
                        : 'Rate unavailable'}
                    </p>
                    {stayText && (
                      <p className="text-muted-foreground text-[11px]">
                        Stay total ({tierSummary.nights} night
                        {tierSummary.nights > 1 ? 's' : ''}, {tierSummary.rooms}{' '}
                        room{tierSummary.rooms > 1 ? 's' : ''}): {stayText}
                      </p>
                    )}
                  </div>
                </div>
                {tierSummary.explanation && (
                  <CardDescription className="text-xs">
                    {tierSummary.explanation}
                  </CardDescription>
                )}
              </CardHeader>
              <CardContent className="flex flex-col gap-2 pt-0">
                {tierHotels.length > 0 ? (
                  <ItemGroup className="gap-2">
                    {tierHotels.map((hotel) => (
                      <HotelCard
                        key={hotel.id ?? hotel.name}
                        hotel={hotel}
                        destination={destination}
                        onSelectHotel={onSelectHotel}
                        selectingOptionId={selectingOptionId}
                        sourceContext={ctx}
                      />
                    ))}
                  </ItemGroup>
                ) : (
                  <div className="text-muted-foreground bg-muted/30 rounded-md p-2.5 text-xs">
                    <p>
                      No direct {tierSummary.label.toLowerCase()} properties
                      were verified from retrieved sources.
                    </p>
                    {tierSummary.bookingLinks.length > 0 && (
                      <ExternalLinksBar
                        links={tierSummary.bookingLinks}
                        className="mt-2"
                      />
                    )}
                  </div>
                )}
                {tierSummary.assumptions.length > 0 && (
                  <p className="text-muted-foreground text-[11px]">
                    {tierSummary.assumptions.join(' · ')}
                  </p>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>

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

function PracticalInfo({
  info,
  evidenceRefs,
  sourceContext,
  sources,
}: {
  info: ResearchPracticalInfo;
  evidenceRefs?: EvidenceRef[];
  sourceContext?: SourceContext;
  sources?: ResearchSource[];
}) {
  const ctx = useResolvedSourceContext(sourceContext, sources);
  const entries = PRACTICAL_FIELDS.flatMap(([key, label]) => {
    const value = info[key];
    return typeof value === 'string' && value.trim()
      ? [{ key: String(key), label, value }]
      : [];
  });

  if (entries.length === 0) {
    return null;
  }

  return (
    <ItemGroup className="gap-2">
      {entries.map((entry) => {
        const fieldRefs = (evidenceRefs ?? []).filter(
          (r) =>
            r.claimKey === entry.key ||
            r.claimKey === `practical_info.${entry.key}` ||
            r.claimKey === 'practical_info'
        );
        return (
          <Item key={entry.label} variant="outline" size="sm">
            <ItemContent>
              <div className="flex flex-wrap items-center gap-1.5">
                <ItemTitle>{entry.label}</ItemTitle>
                <EntityCitations
                  evidenceRefs={fieldRefs}
                  sourceMap={ctx.sourceMap}
                  citationNumberById={ctx.citationNumberById}
                  sourceByNumber={ctx.sourceByNumber}
                />
              </div>
              <ItemDescription className="line-clamp-none">
                {entry.value}
              </ItemDescription>
            </ItemContent>
          </Item>
        );
      })}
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

const TOP_LEVEL_CATEGORY_ORDER = new Set([
  'insights',
  'attractions',
  'accommodation',
  'transportation',
  'practical_info',
  'pricing',
  'images',
]);

function CategoryStatusRow({
  statuses,
  onRetryCategory,
  retryingCategory,
  activeJobCategories = [],
  isRefreshing = false,
}: {
  statuses: CategoryResearchStatus[];
  onRetryCategory?: (category: string) => void;
  retryingCategory?: string | null;
  activeJobCategories?: string[];
  isRefreshing?: boolean;
}) {
  if (statuses.length === 0) {
    return null;
  }
  const hasTopLevel = statuses.some((s) =>
    TOP_LEVEL_CATEGORY_ORDER.has(s.category)
  );
  const visible = hasTopLevel
    ? statuses.filter((s) => TOP_LEVEL_CATEGORY_ORDER.has(s.category))
    : statuses;

  return (
    <section className="flex flex-col gap-2">
      <SectionTitle>Section coverage & retries</SectionTitle>
      <div className="flex flex-wrap gap-2">
        {visible.map((cat) => {
          const isRunning =
            retryingCategory === cat.category ||
            activeJobCategories.includes(cat.category);
          const needsAttention =
            cat.status === 'failed' ||
            cat.status === 'partial' ||
            Boolean(cat.outdated);
          return (
            <div
              key={cat.category}
              title={cat.outdatedReason ?? cat.message ?? undefined}
              className="border-border bg-muted/30 flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs"
            >
              <span className="font-medium">{categoryLabel(cat.category)}</span>
              <Badge
                variant={
                  isRunning
                    ? 'secondary'
                    : cat.status === 'failed'
                      ? 'destructive'
                      : cat.outdated || cat.status === 'partial'
                        ? 'outline'
                        : 'secondary'
                }
                className="text-[10px]"
              >
                {isRunning
                  ? 'Refreshing'
                  : cat.outdated
                    ? 'Outdated'
                    : cat.status === 'completed'
                      ? 'Complete'
                      : cat.status === 'failed'
                        ? 'Failed'
                        : cat.status === 'partial'
                          ? 'Partial'
                          : 'Skipped'}
              </Badge>
              {onRetryCategory && (cat.retryable ?? true) && (
                <Button
                  type="button"
                  size="sm"
                  variant={needsAttention ? 'outline' : 'ghost'}
                  disabled={isRunning || isRefreshing}
                  onClick={() => onRetryCategory(cat.category)}
                  aria-label={`Retry ${categoryLabel(cat.category)}`}
                  className="h-6 px-1.5 text-[11px]"
                >
                  <RefreshCw
                    className={`size-3 ${isRunning ? 'animate-spin' : ''}`}
                  />
                  {needsAttention ? <span className="ml-1">Retry</span> : null}
                </Button>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function ResearchResults({
  result,
  onSelectBookingOption,
  selectingOptionId,
  onRetryCategory,
  retryingCategory,
  activeJobCategories = [],
  isRefreshing = false,
  onExploreAttractions,
}: ResearchResultsProps) {
  const attractionsRetrying =
    retryingCategory === 'attractions' ||
    activeJobCategories.includes('attractions');
  const sourceContext = useMemo(
    () => buildSourceContext(result.sources),
    [result.sources]
  );

  return (
    <Card className="w-full max-w-3xl">
      <CardHeader className="gap-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <CardTitle className="flex flex-wrap items-center gap-2">
              <Sparkles className="text-accent" />
              <span>Research for {result.destination}</span>
              {result.destinationHierarchy?.locationType && (
                <Badge variant="outline" className="text-[11px] capitalize">
                  {result.destinationHierarchy.locationType}
                </Badge>
              )}
              {result.destinationScopeMode === 'country_wide' && (
                <Badge variant="secondary" className="text-[11px]">
                  Country-wide scope
                </Badge>
              )}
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
              Some categories could not be assembled completely right now.
              Available details and sources remain saved below.
            </AlertDescription>
          </Alert>
        )}

        <CategoryStatusRow
          statuses={result.categoryStatuses ?? []}
          onRetryCategory={onRetryCategory}
          retryingCategory={retryingCategory}
          activeJobCategories={activeJobCategories}
          isRefreshing={isRefreshing}
        />

        {result.highlights.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {result.highlights.map((highlight) => (
              <Badge key={highlight} variant="secondary">
                {highlight}
              </Badge>
            ))}
          </div>
        )}

        {(result.confirmedDestinations?.length ?? 0) > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-muted-foreground font-medium">
              Confirmed cities:
            </span>
            {result.confirmedDestinations!.map((city) => (
              <Badge key={city} variant="default" className="text-[11px]">
                {city}
              </Badge>
            ))}
          </div>
        )}

        {result.requiresDestinationSpecificity &&
          (result.suggestedDestinations?.length ?? 0) > 0 && (
            <Alert className="w-full">
              <MapPin className="size-4" />
              <AlertTitle>
                Suggested destinations (not auto-selected)
              </AlertTitle>
              <AlertDescription className="flex flex-col gap-2">
                <span>
                  {result.specificityMessage ||
                    'These destinations appeared in country-level research. Confirm specific cities when generating your itinerary.'}
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {result.suggestedDestinations!.map((loc) => (
                    <Badge
                      key={loc.normalizedName}
                      variant="outline"
                      className="text-[11px]"
                    >
                      {loc.name}
                    </Badge>
                  ))}
                </div>
              </AlertDescription>
            </Alert>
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
          showEmptyAlert
          onRetryAttractions={
            onRetryCategory ? () => onRetryCategory('attractions') : undefined
          }
          retryingAttractions={attractionsRetrying || isRefreshing}
          onExploreAttractions={onExploreAttractions}
          sourceContext={sourceContext}
        />
        <LocalExperiences
          experiences={result.localExperiences}
          destination={result.destination}
          sourceContext={sourceContext}
        />
        <DayTrips
          dayTrips={result.dayTrips ?? []}
          destination={result.destination}
          sourceContext={sourceContext}
        />
        <Restaurants
          restaurants={result.restaurants ?? []}
          destination={result.destination}
          sourceContext={sourceContext}
        />
        <Budget
          budget={result.budget}
          selectionNote={result.bookingSelectionNote}
          sourceContext={sourceContext}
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
                sourceContext={sourceContext}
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
                sourceContext={sourceContext}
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
              <PracticalInfo
                info={result.practicalInfo}
                evidenceRefs={result.evidenceRefs}
                sourceContext={sourceContext}
              />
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
