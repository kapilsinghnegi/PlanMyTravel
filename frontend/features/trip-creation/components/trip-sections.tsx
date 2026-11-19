'use client';

import type { ReactNode } from 'react';
import {
  CalendarDays,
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
import {
  ResearchAttractions,
  ResearchBudgetSummary,
  ResearchResults,
} from './research-results';
import { ResearchProgress } from './research-progress';
import { Spinner } from '@/components/ui/spinner';
import { formatBudget } from '@/features/trip-creation/services/trip-mapping';
import { researchViewState } from '@/features/trip-creation/services/research-mapping';
import type {
  ResearchState,
  TripProfile,
} from '@/features/trip-creation/types';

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
  onGoToChat,
}: SectionProps & {
  researchOutdated: boolean;
  researchError: string | null;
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
      description="What we learned about your destination"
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
            onRetry={onRetryResearch}
          />
        </div>
      )}
      {researchOutdated && hasResult && (
        <Alert className="mb-4 w-full max-w-xl">
          <AlertTitle>Your trip details changed</AlertTitle>
          <AlertDescription>
            These results may be outdated. Run the research again to refresh
            them.
          </AlertDescription>
        </Alert>
      )}
      {hasResult && research.result ? (
        <div className="flex flex-col items-start gap-3">
          <Badge variant="outline">Research complete</Badge>
          <ResearchResults result={research.result} />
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
      description="Places and experiences worth considering"
    >
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            onRetry={onRetryResearch}
          />
        </div>
      )}
      {attractions.length > 0 ? (
        <Card className="w-full max-w-2xl">
          <CardContent className="pt-6">
            <ResearchAttractions attractions={attractions} />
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

export function ItineraryView({
  research,
  loading,
  onGoToChat,
}: Pick<SectionProps, 'research' | 'loading' | 'onGoToChat'>) {
  const { hasResult } = researchViewState(research);

  if (loading) {
    return (
      <LoadingSection
        title="Itinerary"
        description="A day-by-day plan built from your confirmed details"
      />
    );
  }

  return (
    <SectionShell
      title="Itinerary"
      description="A day-by-day plan built from your confirmed details"
    >
      <EmptySection
        icon={<CalendarDays size={18} />}
        title="Itinerary hasn't been generated yet"
        description={
          hasResult
            ? 'Your research is ready. Itinerary generation is the next planning step.'
            : 'Confirm your trip details and complete research before building an itinerary.'
        }
        action={
          <Button type="button" variant="outline" onClick={onGoToChat}>
            Back to the assistant
          </Button>
        }
      />
    </SectionShell>
  );
}

export function BudgetView({
  research,
  profile,
  loading,
  onRetryResearch,
  onGoToChat,
}: SectionProps & { profile: TripProfile }) {
  const { active, failed, hasResult } = researchViewState(research);
  const researchBudget = research.result?.budget;
  const statedBudget = profile.budget.value;

  if (loading) {
    return (
      <LoadingSection
        title="Budget"
        description="Estimated costs and your stated budget"
      />
    );
  }

  return (
    <SectionShell
      title="Budget"
      description="Estimated costs and your stated budget"
    >
      {(active || failed) && (
        <div className="mb-4">
          <ResearchProgress
            status={research.job?.status ?? null}
            onRetry={onRetryResearch}
          />
        </div>
      )}
      {researchBudget ? (
        <Card className="w-full max-w-2xl">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Wallet className="text-accent size-4" />
              Estimated budget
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
    </SectionShell>
  );
}
