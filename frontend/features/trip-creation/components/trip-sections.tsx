'use client';

import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Compass,
  MapPin,
  RefreshCw,
  Search,
  Wallet,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from '@/components/ui/item';
import {
  ResearchAttractions,
  ResearchBudgetSummary,
  ResearchDayTrips,
  ResearchLocalExperiences,
  ResearchResults,
} from './research-results';
import { ResearchProgress } from './research-progress';
import { Spinner } from '@/components/ui/spinner';
import { formatBudget } from '@/features/trip-creation/services/trip-mapping';
import {
  formatPriceSourceLabel,
  formatPricingBasisLabel,
  formatResearchDate,
  formatResearchMoney,
  isResearchActive,
  mapEvidenceRefs,
  researchViewState,
} from '@/features/trip-creation/services/research-mapping';
import {
  buildSourceContext,
  EntityCitations,
} from './inline-citation';
import type { ApiEvidenceRef } from '@/features/trip-creation/types/api';
import { mapItineraryResponse } from '@/features/trip-creation/services/itinerary-mapping';
import { getActiveItinerary } from '@/features/trip-creation/services/trip-api';
import type {
  AttractionSelectionStatus,
  AttractionUserState,
  ResearchState,
  TripProfile,
} from '@/features/trip-creation/types';
import type { Itinerary } from '@/features/trip-creation/types/itinerary';

interface SectionShellProps {
  title: string;
  description: string;
  children: ReactNode;
}

function SectionShell({ title, description, children }: SectionShellProps) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="bg-background border-border flex shrink-0 flex-col gap-1 border-b px-4 py-3">
        <h2 className="text-lg font-bold">{title}</h2>
        <p className="text-muted-foreground text-sm">{description}</p>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-4">{children}</div>
    </div>
  );
}

function EmptySection({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <Card className="mx-auto mt-8 w-full max-w-lg border-dashed shadow-none">
      <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
        <div className="bg-accent-soft text-accent flex size-10 items-center justify-center rounded-full">
          {icon}
        </div>
        <div>
          <p className="font-medium">{title}</p>
          <p className="text-muted-foreground mt-1 text-sm">{description}</p>
        </div>
        {action}
      </CardContent>
    </Card>
  );
}

interface SectionProps {
  research: ResearchState;
  loading?: boolean;
  onRetryResearch?: () => void;
  onGoToChat: () => void;
}

function LoadingSection({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <SectionShell title={title} description={description}>
      <Card className="bg-muted/40 mx-auto mt-8 w-full max-w-lg border-dashed shadow-none">
        <CardContent className="text-muted-foreground flex items-center gap-3 py-8">
          <Spinner />
          <span className="text-sm">Loading your trip…</span>
        </CardContent>
      </Card>
    </SectionShell>
  );
}

export function ResearchView({
  research,
  researchOutdated,
  researchError,
  loading,
  onRetryResearch,
  onRefreshResearch,
  onRetryCategory,
  retryingCategory,
  onExploreAttractions,
  onSelectBookingOption,
  selectingOptionId,
  onGoToChat,
}: SectionProps & {
  researchOutdated: boolean;
  researchError: string | null;
  onRefreshResearch?: () => void;
  onRetryCategory?: (category: string) => void;
  retryingCategory?: string | null;
  onExploreAttractions?: () => void;
  onSelectBookingOption?: (selection: {
    hotelId?: string;
    routeId?: string;
  }) => void;
  selectingOptionId?: string | null;
}) {
  const { active, failed, hasResult } = researchViewState(research);
  const refreshFailed = research.job?.status === 'failed' && hasResult;
  const refreshAction = onRefreshResearch ?? onRetryResearch;
  const activeJobCategories = (research.activeJobs ?? [])
    .filter((j) => isResearchActive(j.status) && j.targetCategory)
    .map((j) => j.targetCategory as string);
  const fullRefreshRunning =
    isResearchActive(research.job?.status) &&
    (research.job?.runType ?? 'full') === 'full';
  const outdatedEntries = Object.entries(research.outdatedCategories ?? {});
  const completenessLabel =
    research.result?.completenessStatus === 'partial' ||
    research.result?.synthesisStatus === 'incomplete'
      ? 'Partial research'
      : 'Research complete';

  if (loading) {
    return (
      <LoadingSection
        title="Research"
        description="What we learned about your destination"
      />
    );
  }

  return (
    <SectionShell
      title="Research"
      description="Structured destination guide, hotel comparison, transport routes, and verified sources"
    >
      {researchError && (
        <Alert variant="destructive" className="mb-4 w-full max-w-3xl">
          <AlertTitle>Research couldn&apos;t start</AlertTitle>
          <AlertDescription>{researchError}</AlertDescription>
        </Alert>
      )}
      {(active || failed || refreshFailed) && (
        <div className="mb-4 flex flex-col gap-2">
          <ResearchProgress
            status={research.job?.status ?? null}
            stages={research.job?.stages}
            targetCategory={research.job?.targetCategory ?? null}
            failureReason={research.job?.failureReason ?? null}
            hasPreviousResult={hasResult}
            onRetry={
              research.job?.runType === 'category_retry' &&
              research.job?.targetCategory &&
              onRetryCategory
                ? () => onRetryCategory(research.job!.targetCategory!)
                : refreshAction
            }
          />
          {active && hasResult && (
            <Alert className="w-full max-w-3xl">
              <AlertTitle>Refreshing research</AlertTitle>
              <AlertDescription>
                Showing your previous saved results until the new research
                finishes.
              </AlertDescription>
            </Alert>
          )}
        </div>
      )}
      {researchOutdated && hasResult && (
        <Alert className="mb-4 w-full max-w-3xl">
          <AlertTriangle className="size-4" />
          <AlertTitle>Your trip details changed</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <span>
              {outdatedEntries.length > 0
                ? `Affected sections: ${outdatedEntries
                    .map(
                      ([cat, reason]) => `${cat.replace(/_/g, ' ')} (${reason})`
                    )
                    .join(', ')}.`
                : 'These results may be outdated. Run research again to refresh them.'}
            </span>
            <div className="flex flex-wrap gap-2">
              {onRetryCategory &&
                outdatedEntries.slice(0, 4).map(([cat]) => (
                  <Button
                    key={cat}
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={active}
                    onClick={() => onRetryCategory(cat)}
                  >
                    <RefreshCw className="mr-1.5 size-3.5" />
                    Retry {cat.replace(/_/g, ' ')}
                  </Button>
                ))}
              {refreshAction && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={fullRefreshRunning}
                  onClick={refreshAction}
                >
                  <RefreshCw className="mr-1.5 size-3.5" />
                  Research again
                </Button>
              )}
            </div>
          </AlertDescription>
        </Alert>
      )}
      {hasResult && research.result ? (
        <div className="flex flex-col items-start gap-3">
          <div className="flex w-full max-w-3xl flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={
                  completenessLabel === 'Partial research'
                    ? 'outline'
                    : 'secondary'
                }
              >
                {completenessLabel}
              </Badge>
              {research.result.lastResearchedAt && (
                <span className="text-muted-foreground text-xs">
                  Updated {formatResearchDate(research.result.lastResearchedAt)}
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {onExploreAttractions && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onExploreAttractions}
                >
                  <Compass className="mr-1.5 size-3.5" />
                  Explore attractions
                </Button>
              )}
              {refreshAction && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={fullRefreshRunning}
                  onClick={refreshAction}
                >
                  <RefreshCw
                    className={`mr-1.5 size-3.5 ${
                      fullRefreshRunning ? 'animate-spin' : ''
                    }`}
                  />
                  {fullRefreshRunning ? 'Refreshing...' : 'Research again'}
                </Button>
              )}
            </div>
          </div>
          <ResearchResults
            result={research.result}
            onSelectBookingOption={onSelectBookingOption}
            selectingOptionId={selectingOptionId}
            onRetryCategory={onRetryCategory}
            retryingCategory={retryingCategory}
            activeJobCategories={activeJobCategories}
            isRefreshing={fullRefreshRunning}
            onExploreAttractions={onExploreAttractions}
          />
        </div>
      ) : (
        !active &&
        !failed && (
          <EmptySection
            icon={<Search size={18} />}
            title="No research yet"
            description="Confirm your trip details in the conversation and start research to see destination guidance here."
            action={
              <Button type="button" variant="outline" onClick={onGoToChat}>
                Back to the assistant
              </Button>
            }
          />
        )
      )}
    </SectionShell>
  );
}

export function AttractionsView({
  research,
  loading,
  onRetryResearch,
  onRetryCategory,
  retryingCategory,
  onUpdateAttractionSelection,
  updatingAttractionId,
  onGoToResearch,
  onGoToChat,
}: SectionProps & {
  onRetryCategory?: (category: string) => void;
  retryingCategory?: string | null;
  onUpdateAttractionSelection?: (payload: {
    attraction_id: string;
    name: string;
    category?: string | null;
    state: AttractionUserState;
  }) => void;
  updatingAttractionId?: string | null;
  onGoToResearch?: () => void;
}) {
  const { active, failed, hasResult } = researchViewState(research);
  const attractions = research.result?.attractions ?? [];
  const experiences = research.result?.localExperiences ?? [];
  const dayTrips = research.result?.dayTrips ?? [];
  const destination = research.result?.destination;
  const selections = research.attractionSelections ?? [];
  const selectionsById: Record<string, AttractionSelectionStatus> = {};
  for (const sel of selections) {
    selectionsById[sel.attractionId] = sel;
  }
  const unconfirmedSelections = selections.filter((sel) => sel.isUnconfirmed);
  const hasAny =
    attractions.length > 0 || experiences.length > 0 || dayTrips.length > 0;
  const attractionsBusy = retryingCategory === 'attractions' || active;

  if (loading) {
    return (
      <LoadingSection
        title="Attractions"
        description="Places and experiences worth considering"
      />
    );
  }

  return (
    <SectionShell
      title="Attractions"
      description="Landmarks, local experiences, and day trips — select your must-visit picks for itinerary planning"
    >
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            targetCategory={research.job?.targetCategory ?? null}
            failureReason={research.job?.failureReason ?? null}
            hasPreviousResult={hasResult}
            onRetry={
              onRetryCategory
                ? () => onRetryCategory('attractions')
                : onRetryResearch
            }
          />
        </div>
      )}
      {unconfirmedSelections.length > 0 && (
        <Alert className="mb-4 w-full max-w-3xl">
          <AlertTriangle className="size-4" />
          <AlertTitle>Saved attractions needing review</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <span>
              These saved picks were not found in the latest research update. We
              kept your choices so nothing was lost.
            </span>
            <div className="flex flex-wrap gap-2">
              {unconfirmedSelections.map((sel) => (
                <div
                  key={sel.attractionId}
                  className="border-border bg-muted/40 flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs"
                >
                  <span className="font-medium">{sel.name}</span>
                  <Badge variant="outline">Unconfirmed after refresh</Badge>
                  {onUpdateAttractionSelection && (
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={updatingAttractionId === sel.attractionId}
                      onClick={() =>
                        onUpdateAttractionSelection({
                          attraction_id: sel.attractionId,
                          name: sel.name,
                          category: sel.category,
                          state: 'recommended',
                        })
                      }
                      className="h-6 px-1.5 text-[11px]"
                    >
                      Remove
                    </Button>
                  )}
                </div>
              ))}
            </div>
          </AlertDescription>
        </Alert>
      )}
      {hasAny ? (
        <Card className="w-full max-w-3xl">
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="secondary">
                {attractions.length} attraction
                {attractions.length === 1 ? '' : 's'}
              </Badge>
              {selections.length > 0 && (
                <Badge variant="outline">
                  {selections.filter((s) => s.state !== 'excluded').length}{' '}
                  saved picks
                </Badge>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              {onGoToResearch && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={onGoToResearch}
                >
                  Back to research
                </Button>
              )}
              {onRetryCategory && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={attractionsBusy}
                  onClick={() => onRetryCategory('attractions')}
                >
                  <RefreshCw
                    className={`mr-1.5 size-3.5 ${
                      attractionsBusy ? 'animate-spin' : ''
                    }`}
                  />
                  {attractionsBusy ? 'Refreshing...' : 'Refresh attractions'}
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-6 pt-2">
            <ResearchAttractions
              attractions={attractions}
              destination={destination}
              showEmptyAlert
              onRetryAttractions={
                onRetryCategory
                  ? () => onRetryCategory('attractions')
                  : onRetryResearch
              }
              retryingAttractions={attractionsBusy}
              selectionsById={selectionsById}
              onUpdateSelection={onUpdateAttractionSelection}
              updatingAttractionId={updatingAttractionId}
              sources={research.result?.sources}
            />
            <ResearchLocalExperiences
              experiences={experiences}
              destination={destination}
              sources={research.result?.sources}
            />
            <ResearchDayTrips
              dayTrips={dayTrips}
              destination={destination}
              sources={research.result?.sources}
            />
          </CardContent>
        </Card>
      ) : (
        !active &&
        !failed && (
          <EmptySection
            icon={<MapPin size={18} />}
            title={
              hasResult ? 'No attractions found' : 'Attractions are not ready'
            }
            description={
              hasResult
                ? 'This research run did not return attractions yet. Retry attraction discovery or return to the assistant.'
                : 'Research your destination first, then attractions will appear here.'
            }
            action={
              <div className="flex flex-wrap justify-center gap-2">
                {hasResult && onRetryCategory && (
                  <Button
                    type="button"
                    variant="default"
                    disabled={attractionsBusy}
                    onClick={() => onRetryCategory('attractions')}
                  >
                    <RefreshCw className="mr-1.5 size-3.5" />
                    Retry attractions
                  </Button>
                )}
                <Button type="button" variant="outline" onClick={onGoToChat}>
                  Back to the assistant
                </Button>
              </div>
            }
          />
        )
      )}
    </SectionShell>
  );
}

export { ItineraryView } from './itinerary-view';

export function BudgetView({
  tripId,
  guestSessionId,
  isAuthenticated = false,
  itineraryVersionKey = 0,
  research,
  profile,
  loading,
  onRetryResearch,
  onGoToChat,
}: SectionProps & {
  tripId?: string | null;
  guestSessionId?: string | null;
  isAuthenticated?: boolean;
  itineraryVersionKey?: number;
  profile: TripProfile;
}) {
  const { active, failed, hasResult } = researchViewState(research);
  const researchBudget = research.result?.budget;
  const statedBudget = profile.budget.value;
  const [activeItinerary, setActiveItinerary] = useState<Itinerary | null>(
    null
  );
  const canAccessTrip = Boolean(tripId && (isAuthenticated || guestSessionId));
  const budgetSourceContext = useMemo(
    () =>
      buildSourceContext(
        activeItinerary?.sources ?? research.result?.sources ?? []
      ),
    [activeItinerary?.sources, research.result?.sources]
  );

  useEffect(() => {
    if (!canAccessTrip || !tripId) return;
    let cancelled = false;
    void getActiveItinerary(tripId, guestSessionId ?? null)
      .then((res) => {
        if (!cancelled && res) {
          setActiveItinerary(mapItineraryResponse(res));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [canAccessTrip, tripId, guestSessionId, itineraryVersionKey]);

  if (loading) {
    return (
      <LoadingSection
        title="Budget"
        description="Estimated costs and your stated budget"
      />
    );
  }

  const itineraryBudgetMeta = activeItinerary?.generationMetadata
    ?.budget_analysis as
    | {
        total_estimated_cost?: number;
        verified_subtotal?: number | null;
        estimated_subtotal?: number | null;
        per_person_estimate?: number | null;
        budget_limit?: number | null;
        currency?: string;
        completeness_status?: string;
        is_within_budget?: boolean | null;
        budget_fit_status?: string | null;
        deviation_amount?: number;
        deviation_percentage?: number;
        remaining_budget?: number | null;
        nights?: number | null;
        rooms?: number | null;
        travellers?: number;
        assumptions?: string[];
        missing_categories?: string[];
        unconverted_categories?: string[];
        has_stale_fx?: boolean;
        fx_disclaimer?: string | null;
        explanation?: string;
        suggestions?: string[];
        breakdown?: Array<{
          category: string;
          amount: number;
          percentage: number;
          currency?: string;
          original_amount?: number | null;
          original_currency?: string | null;
          converted_amount?: number | null;
          fx_rate_date?: string | null;
          conversion_status?: string | null;
          scope?: string;
          pricing_basis?: string | null;
          unit_amount?: number | null;
          nights?: number | null;
          rooms?: number | null;
          travellers?: number | null;
          price_source?: string | null;
          calculation_label?: string | null;
          assumption_note?: string | null;
          is_missing?: boolean;
          note?: string | null;
          source_ids?: string[];
          evidence_refs?: ApiEvidenceRef[];
        }>;
      }
    | undefined;

  const metaCurrency =
    itineraryBudgetMeta?.currency ?? activeItinerary?.currency ?? 'USD';
  const metaPerPerson = formatResearchMoney(
    itineraryBudgetMeta?.per_person_estimate ?? null,
    metaCurrency
  );
  const metaTarget = formatResearchMoney(
    itineraryBudgetMeta?.budget_limit ?? null,
    metaCurrency
  );
  const metaRemaining = formatResearchMoney(
    itineraryBudgetMeta?.remaining_budget ?? null,
    metaCurrency
  );
  const metaOver =
    itineraryBudgetMeta?.deviation_amount &&
    itineraryBudgetMeta.deviation_amount > 0
      ? formatResearchMoney(itineraryBudgetMeta.deviation_amount, metaCurrency)
      : null;
  const metaFitStatus = itineraryBudgetMeta?.budget_fit_status ?? null;
  const metaVerified =
    itineraryBudgetMeta?.verified_subtotal != null &&
    itineraryBudgetMeta.verified_subtotal > 0
      ? formatResearchMoney(itineraryBudgetMeta.verified_subtotal, metaCurrency)
      : null;
  const metaEstimated =
    itineraryBudgetMeta?.estimated_subtotal != null &&
    itineraryBudgetMeta.estimated_subtotal > 0
      ? formatResearchMoney(
          itineraryBudgetMeta.estimated_subtotal,
          metaCurrency
        )
      : null;

  return (
    <SectionShell
      title="Budget"
      description="Reconciled cost estimates across flights, stays, meals, transport, and activities"
    >
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            onRetry={onRetryResearch}
          />
        </div>
      )}

      <div className="flex flex-col gap-5">
        {itineraryBudgetMeta && (
          <Card className="w-full max-w-3xl">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2">
                  <Wallet className="text-accent size-4" />
                  Active itinerary budget ({activeItinerary?.title})
                </CardTitle>
                {itineraryBudgetMeta.completeness_status && (
                  <Badge variant="outline" className="capitalize">
                    {itineraryBudgetMeta.completeness_status}
                  </Badge>
                )}
              </div>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div className="flex flex-wrap items-baseline gap-3">
                  <span className="text-foreground text-xl font-bold">
                    {formatResearchMoney(
                      itineraryBudgetMeta.total_estimated_cost ??
                        activeItinerary?.totalCost ??
                        null,
                      metaCurrency
                    ) ?? 'Unavailable'}
                  </span>
                  {metaPerPerson &&
                    (itineraryBudgetMeta.travellers ?? 1) > 1 && (
                      <span className="text-muted-foreground text-xs">
                        ({metaPerPerson} / person)
                      </span>
                    )}
                </div>
                {itineraryBudgetMeta.is_within_budget === true && (
                  <Badge variant="secondary" className="gap-1">
                    <CheckCircle2 className="size-3" />
                    Within budget
                    {metaRemaining ? ` (${metaRemaining} buffer)` : ''}
                  </Badge>
                )}
                {itineraryBudgetMeta.is_within_budget !== true &&
                  metaFitStatus === 'estimated_within_budget' && (
                    <Badge variant="outline">
                      Estimated within budget (partial/indicative)
                    </Badge>
                  )}
                {itineraryBudgetMeta.is_within_budget === false && (
                  <Badge variant="destructive">
                    Exceeds target budget{metaOver ? ` by ${metaOver}` : ''}
                  </Badge>
                )}
                {metaFitStatus === 'conversion_unavailable' && (
                  <Badge variant="outline">
                    Currency conversion unavailable
                  </Badge>
                )}
                {metaFitStatus === 'stale_fx' && (
                  <Badge variant="outline">Stale FX rate</Badge>
                )}
              </div>

              {(metaVerified || metaEstimated) && (
                <p className="text-muted-foreground text-xs">
                  {metaVerified ? `Verified subtotal: ${metaVerified}` : ''}
                  {metaVerified && metaEstimated ? ' · ' : ''}
                  {metaEstimated ? `Estimated subtotal: ${metaEstimated}` : ''}
                </p>
              )}

              {metaTarget && (
                <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                  <span>Target budget: {metaTarget}</span>
                  {metaRemaining &&
                    itineraryBudgetMeta.is_within_budget === true && (
                      <span>Remaining: {metaRemaining}</span>
                    )}
                  {metaOver &&
                    itineraryBudgetMeta.is_within_budget === false && (
                      <span>Over target: +{metaOver}</span>
                    )}
                </div>
              )}

              {itineraryBudgetMeta.unconverted_categories &&
                itineraryBudgetMeta.unconverted_categories.length > 0 && (
                  <Alert>
                    <AlertTitle>Unconverted currency categories</AlertTitle>
                    <AlertDescription className="text-xs">
                      Exchange rates unavailable for:{' '}
                      {itineraryBudgetMeta.unconverted_categories.join(', ')}.
                      These are excluded from the {metaCurrency} total.
                    </AlertDescription>
                  </Alert>
                )}

              {itineraryBudgetMeta.has_stale_fx && (
                <Alert>
                  <AlertTitle>Stale exchange rate warning</AlertTitle>
                  <AlertDescription className="text-xs">
                    One or more FX rates used here are older than 5 days; verify
                    live rates before booking.
                  </AlertDescription>
                </Alert>
              )}

              {itineraryBudgetMeta.missing_categories &&
                itineraryBudgetMeta.missing_categories.length > 0 && (
                  <Alert>
                    <AlertTitle>Unpriced budget categories</AlertTitle>
                    <AlertDescription className="text-xs">
                      Missing or unverified:{' '}
                      {itineraryBudgetMeta.missing_categories.join(', ')}.
                      Verify live prices before finalizing.
                    </AlertDescription>
                  </Alert>
                )}

              {itineraryBudgetMeta.explanation && (
                <p className="text-muted-foreground text-xs leading-relaxed">
                  {itineraryBudgetMeta.explanation}
                </p>
              )}

              {itineraryBudgetMeta.breakdown &&
                itineraryBudgetMeta.breakdown.length > 0 && (
                  <ItemGroup className="gap-2">
                    {itineraryBudgetMeta.breakdown.map((b) => {
                      const basisLabel = formatPricingBasisLabel(
                        b.pricing_basis ?? b.scope
                      );
                      const sourceLabel = formatPriceSourceLabel(
                        b.price_source
                      );
                      const targetCurr = b.currency ?? metaCurrency;
                      const origStr =
                        b.original_amount != null && b.original_currency
                          ? formatResearchMoney(
                              b.original_amount,
                              b.original_currency
                            )
                          : null;
                      const hasDistinctOrig =
                        Boolean(origStr) &&
                        Boolean(b.original_currency) &&
                        b.original_currency !== targetCurr;
                      const isFxUnavailable =
                        b.conversion_status === 'unavailable';
                      const dispAmt = b.is_missing
                        ? 'Unverified'
                        : isFxUnavailable && origStr
                          ? `${origStr} (FX unavailable)`
                          : (formatResearchMoney(b.amount, targetCurr) ?? '—');
                      return (
                        <Item key={b.category} variant="outline" size="sm">
                          <ItemContent>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <ItemTitle>{b.category}</ItemTitle>
                              {basisLabel && !b.is_missing && (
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
                              {b.conversion_status === 'stale' && (
                                <Badge
                                  variant="outline"
                                  className="text-[10px] font-normal"
                                >
                                  Stale FX
                                </Badge>
                              )}
                              <EntityCitations
                                evidenceRefs={mapEvidenceRefs(b.evidence_refs)}
                                sourceIds={b.source_ids}
                                sourceMap={budgetSourceContext.sourceMap}
                                citationNumberById={
                                  budgetSourceContext.citationNumberById
                                }
                                sourceByNumber={
                                  budgetSourceContext.sourceByNumber
                                }
                              />
                            </div>
                            {b.calculation_label && !b.is_missing && (
                              <ItemDescription className="text-foreground/85 font-medium">
                                {b.calculation_label}
                              </ItemDescription>
                            )}
                            {b.assumption_note && (
                              <ItemDescription>
                                {b.assumption_note}
                              </ItemDescription>
                            )}
                            {b.note && (
                              <ItemDescription>{b.note}</ItemDescription>
                            )}
                          </ItemContent>
                          <div className="text-right">
                            <span className="text-sm font-medium">
                              {hasDistinctOrig && !isFxUnavailable
                                ? `~${dispAmt}`
                                : dispAmt}
                            </span>
                            {hasDistinctOrig && !isFxUnavailable && (
                              <p className="text-muted-foreground text-[11px]">
                                Orig: {origStr}
                                {b.fx_rate_date ? ` · ${b.fx_rate_date}` : ''}
                              </p>
                            )}
                          </div>
                        </Item>
                      );
                    })}
                  </ItemGroup>
                )}

              {itineraryBudgetMeta.fx_disclaimer && (
                <p className="text-muted-foreground text-[11px]">
                  {itineraryBudgetMeta.fx_disclaimer}
                </p>
              )}

              {itineraryBudgetMeta.suggestions &&
                itineraryBudgetMeta.suggestions.length > 0 && (
                  <div className="bg-muted/40 rounded-md p-3 text-xs">
                    <p className="text-foreground font-medium">
                      Cost-saving suggestions
                    </p>
                    <ul className="text-muted-foreground mt-1 list-disc space-y-1 pl-4">
                      {itineraryBudgetMeta.suggestions.map((tip) => (
                        <li key={tip}>{tip}</li>
                      ))}
                    </ul>
                  </div>
                )}
            </CardContent>
          </Card>
        )}

        {researchBudget ? (
          <Card className="w-full max-w-3xl">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Wallet className="text-accent size-4" />
                Destination research budget estimate
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ResearchBudgetSummary
                budget={researchBudget}
                sources={research.result?.sources}
              />
            </CardContent>
          </Card>
        ) : statedBudget ? (
          <Card className="w-full max-w-lg">
            <CardHeader>
              <CardTitle>Your stated budget</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-lg font-semibold">
                {formatBudget(statedBudget)}
              </p>
              {!hasResult && (
                <p className="text-muted-foreground mt-2 text-sm">
                  Research estimates will appear here once research completes.
                </p>
              )}
            </CardContent>
          </Card>
        ) : (
          !active &&
          !failed && (
            <EmptySection
              icon={<Wallet size={18} />}
              title="No budget yet"
              description="Share a budget in the conversation, or complete research to see cost estimates."
              action={
                <Button type="button" variant="outline" onClick={onGoToChat}>
                  <Compass />
                  Back to the assistant
                </Button>
              }
            />
          )
        )}
      </div>
    </SectionShell>
  );
}
