'use client';

import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import {
  CheckCircle2,
  Compass,
  MapPin,
  Search,
  Wallet,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from '@/components/ui/alert';
import { Item, ItemContent, ItemDescription, ItemGroup, ItemTitle } from '@/components/ui/item';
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
import { formatResearchMoney, researchViewState } from '@/features/trip-creation/services/research-mapping';
import { mapItineraryResponse } from '@/features/trip-creation/services/itinerary-mapping';
import { getActiveItinerary } from '@/features/trip-creation/services/trip-api';
import type {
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
  onSelectBookingOption,
  selectingOptionId,
  onGoToChat,
}: SectionProps & {
  researchOutdated: boolean;
  researchError: string | null;
  onSelectBookingOption?: (selection: { hotelId?: string; routeId?: string }) => void;
  selectingOptionId?: string | null;
}) {
  const { active, failed, hasResult } = researchViewState(research);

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
        <Alert variant="destructive" className="mb-4 w-full max-w-xl">
          <AlertTitle>Research couldn&apos;t start</AlertTitle>
          <AlertDescription>{researchError}</AlertDescription>
        </Alert>
      )}
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            stages={research.job?.stages}
            onRetry={onRetryResearch}
          />
        </div>
      )}
      {researchOutdated && hasResult && (
        <Alert className="mb-4 w-full max-w-xl">
          <AlertTitle>Your trip details changed</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              These results may be outdated. Run the research again to refresh them.
            </span>
            {onRetryResearch && !active && (
              <Button type="button" size="sm" variant="outline" onClick={onRetryResearch}>
                Refresh research
              </Button>
            )}
          </AlertDescription>
        </Alert>
      )}
      {hasResult && research.result ? (
        <div className="flex flex-col items-start gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">Research complete</Badge>
            {onRetryResearch &&
              !active &&
              research.result.synthesisStatus === 'incomplete' && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onRetryResearch}
                >
                  Refresh incomplete research
                </Button>
              )}
          </div>
          <ResearchResults
            result={research.result}
            onSelectBookingOption={onSelectBookingOption}
            selectingOptionId={selectingOptionId}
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
  onGoToChat,
}: SectionProps) {
  const { active, failed, hasResult } = researchViewState(research);
  const attractions = research.result?.attractions ?? [];
  const experiences = research.result?.localExperiences ?? [];
  const dayTrips = research.result?.dayTrips ?? [];
  const destination = research.result?.destination;
  const hasAny = attractions.length > 0 || experiences.length > 0 || dayTrips.length > 0;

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
      description="Landmarks, local experiences, and day trips organized with hours and discovery links"
    >
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            onRetry={onRetryResearch}
          />
        </div>
      )}
      {hasAny ? (
        <Card className="w-full max-w-3xl">
          <CardContent className="flex flex-col gap-6 pt-6">
            <ResearchAttractions
              attractions={attractions}
              destination={destination}
            />
            <ResearchLocalExperiences
              experiences={experiences}
              destination={destination}
            />
            <ResearchDayTrips
              dayTrips={dayTrips}
              destination={destination}
            />
          </CardContent>
        </Card>
      ) : (
        !active &&
        !failed && (
          <EmptySection
            icon={<MapPin size={18} />}
            title={hasResult ? 'No attractions found' : 'Attractions are not ready'}
            description={
              hasResult
                ? 'The research did not return attraction suggestions.'
                : 'Research your destination first, then attractions will appear here.'
            }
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

export { ItineraryView } from './itinerary-view';

export function BudgetView({
  tripId,
  guestSessionId,
  itineraryVersionKey = 0,
  research,
  profile,
  loading,
  onRetryResearch,
  onGoToChat,
}: SectionProps & {
  tripId?: string | null;
  guestSessionId?: string | null;
  itineraryVersionKey?: number;
  profile: TripProfile;
}) {
  const { active, failed, hasResult } = researchViewState(research);
  const researchBudget = research.result?.budget;
  const statedBudget = profile.budget.value;
  const [activeItinerary, setActiveItinerary] = useState<Itinerary | null>(null);

  useEffect(() => {
    if (!tripId || !guestSessionId) return;
    let cancelled = false;
    void getActiveItinerary(tripId, guestSessionId)
      .then((res) => {
        if (!cancelled && res) {
          setActiveItinerary(mapItineraryResponse(res));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [tripId, guestSessionId, itineraryVersionKey]);

  if (loading) {
    return (
      <LoadingSection
        title="Budget"
        description="Estimated costs and your stated budget"
      />
    );
  }

  const itineraryBudgetMeta = activeItinerary?.generationMetadata?.budget_analysis as
    | {
        total_estimated_cost?: number;
        currency?: string;
        completeness_status?: string;
        is_within_budget?: boolean | null;
        missing_categories?: string[];
        explanation?: string;
        suggestions?: string[];
        breakdown?: Array<{
          category: string;
          amount: number;
          percentage: number;
          currency?: string;
          is_missing?: boolean;
          note?: string | null;
        }>;
      }
    | undefined;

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
                <span className="text-foreground text-xl font-bold">
                  {formatResearchMoney(
                    itineraryBudgetMeta.total_estimated_cost ?? activeItinerary?.totalCost ?? null,
                    itineraryBudgetMeta.currency ?? activeItinerary?.currency ?? 'USD'
                  ) ?? 'Unavailable'}
                </span>
                {itineraryBudgetMeta.is_within_budget === true && (
                  <Badge variant="secondary" className="gap-1">
                    <CheckCircle2 className="size-3" />
                    Within budget
                  </Badge>
                )}
                {itineraryBudgetMeta.is_within_budget === false && (
                  <Badge variant="destructive">Exceeds target budget</Badge>
                )}
              </div>

              {itineraryBudgetMeta.explanation && (
                <p className="text-muted-foreground text-xs leading-relaxed">
                  {itineraryBudgetMeta.explanation}
                </p>
              )}

              {itineraryBudgetMeta.breakdown && itineraryBudgetMeta.breakdown.length > 0 && (
                <ItemGroup className="gap-2">
                  {itineraryBudgetMeta.breakdown.map((b) => (
                    <Item key={b.category} variant="outline" size="sm">
                      <ItemContent>
                        <ItemTitle>{b.category}</ItemTitle>
                        {b.note && <ItemDescription>{b.note}</ItemDescription>}
                      </ItemContent>
                      <span className="text-sm font-medium">
                        {b.is_missing
                          ? 'Unverified'
                          : (formatResearchMoney(
                              b.amount,
                              b.currency ?? itineraryBudgetMeta.currency ?? 'USD'
                            ) ?? '—')}
                      </span>
                    </Item>
                  ))}
                </ItemGroup>
              )}

              {itineraryBudgetMeta.suggestions && itineraryBudgetMeta.suggestions.length > 0 && (
                <div className="bg-muted/40 rounded-md p-3 text-xs">
                  <p className="text-foreground font-medium">Cost-saving suggestions</p>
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
              <ResearchBudgetSummary budget={researchBudget} />
            </CardContent>
          </Card>
        ) : statedBudget ? (
          <Card className="w-full max-w-lg">
            <CardHeader>
              <CardTitle>Your stated budget</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="text-lg font-semibold">{formatBudget(statedBudget)}</p>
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
