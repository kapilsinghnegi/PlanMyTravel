'use client';

import { useState } from 'react';
import { AlertCircle, CheckCircle2, Circle, RefreshCw } from 'lucide-react';

import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
} from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace';
import { isResearchActive } from '@/features/trip-creation/services/research-mapping';
import type {
  ResearchJobStatus,
  ResearchStage,
} from '@/features/trip-creation/types';

interface ResearchProgressProps {
  status: ResearchJobStatus | null;
  stages?: ResearchStage[];
  onRetry?: () => void;
  defaultOpen?: boolean;
  targetCategory?: string | null;
  failureReason?: string | null;
  hasPreviousResult?: boolean;
}

const DEFAULT_STAGES: Array<{
  key: string;
  label: string;
  description: string;
}> = [
  {
    key: 'preferences',
    label: 'Understanding preferences',
    description: 'Trip details and constraints confirmed',
  },
  {
    key: 'destination',
    label: 'Researching destination',
    description: 'Overview, practical info, and destination vibe',
  },
  {
    key: 'attractions',
    label: 'Finding attractions',
    description: 'Top sights, cultural spots, and local experiences',
  },
  {
    key: 'transportation',
    label: 'Comparing travel options',
    description: 'Flights, trains, and local transfers',
  },
  {
    key: 'accommodation',
    label: 'Finding suitable accommodation',
    description: 'Hotels, stay areas, and booking links',
  },
  {
    key: 'budget',
    label: 'Estimating budget',
    description: 'Analysing scoped costs and category totals',
  },
  {
    key: 'synthesis',
    label: 'Organizing booking links',
    description: 'Compiling structured recommendations and provider links',
  },
];

export function ResearchProgress({
  status,
  stages,
  onRetry,
  defaultOpen = true,
  targetCategory,
  failureReason,
  hasPreviousResult = false,
}: ResearchProgressProps) {
  const [open, setOpen] = useState(defaultOpen);
  const categoryLabel = targetCategory
    ? targetCategory.replace(/_/g, ' ')
    : null;

  if (status === 'failed') {
    return (
      <Alert variant="destructive" className="w-full max-w-2xl">
        <AlertCircle className="size-4" />
        <AlertTitle>
          {categoryLabel
            ? `Could not refresh ${categoryLabel}`
            : "Research didn't finish"}
        </AlertTitle>
        <AlertDescription>
          {failureReason
            ? failureReason
            : 'Your trip details are saved. You can try the research again.'}
          {hasPreviousResult
            ? ' Your previous research results are preserved below.'
            : ''}
        </AlertDescription>
        {onRetry && (
          <AlertAction>
            <Button type="button" size="sm" variant="outline" onClick={onRetry}>
              <RefreshCw className="size-3.5" />
              {categoryLabel ? `Retry ${categoryLabel}` : 'Try research again'}
            </Button>
          </AlertAction>
        )}
      </Alert>
    );
  }

  if (!isResearchActive(status)) {
    return null;
  }

  const effectiveStages: ResearchStage[] =
    stages && stages.length > 0
      ? stages
      : DEFAULT_STAGES.map((s, idx) => ({
          key: s.key,
          label: s.label,
          status: idx === 0 ? 'completed' : idx === 1 ? 'running' : 'pending',
          description: s.description,
        }));

  const activeStage =
    effectiveStages.find((s) => s.status === 'running') ??
    effectiveStages.find((s) => s.status === 'error') ??
    effectiveStages[effectiveStages.length - 1];

  const completedCount = effectiveStages.filter(
    (s) => s.status === 'completed'
  ).length;
  const totalCount = effectiveStages.length;

  return (
    <div className="border-border/80 bg-muted/30 w-full max-w-xl rounded-xl border border-dashed p-3 shadow-none">
      <Trace className="w-full">
        <TraceCollapsible open={open} onOpenChange={setOpen}>
          <TraceCollapsibleTrigger className="w-full justify-between pr-1">
            <TraceLine status="running">
              <TraceIcon>
                <Spinner className="text-accent size-3.5" />
              </TraceIcon>
              <TraceTitle className="text-foreground font-medium">
                {activeStage?.label ?? 'Researching destination…'}
              </TraceTitle>
              <TraceDescription>
                {completedCount} of {totalCount} steps
              </TraceDescription>
            </TraceLine>
          </TraceCollapsibleTrigger>

          <TraceCollapsibleContent className="border-border/60 mt-3 space-y-1.5 border-l-2 pl-3">
            {effectiveStages.map((stage) => {
              const traceStatus =
                stage.status === 'running'
                  ? 'running'
                  : stage.status === 'error'
                    ? 'error'
                    : stage.status === 'pending'
                      ? 'pending'
                      : undefined;

              return (
                <div key={stage.key} className="flex items-start gap-2 py-0.5">
                  <TraceLine status={traceStatus} className="gap-2 text-xs">
                    <TraceIcon className="mt-0.5">
                      {stage.status === 'completed' && (
                        <CheckCircle2 className="size-3.5 text-emerald-600 dark:text-emerald-400" />
                      )}
                      {stage.status === 'running' && (
                        <Spinner className="text-accent size-3.5" />
                      )}
                      {stage.status === 'error' && (
                        <AlertCircle className="text-destructive size-3.5" />
                      )}
                      {stage.status === 'pending' && (
                        <Circle className="text-muted-foreground/40 size-3.5" />
                      )}
                    </TraceIcon>
                    <div className="flex flex-col">
                      <TraceTitle
                        className={
                          stage.status === 'running'
                            ? 'text-foreground font-medium'
                            : stage.status === 'completed'
                              ? 'text-foreground/90'
                              : 'text-muted-foreground'
                        }
                      >
                        {stage.label}
                      </TraceTitle>
                      {stage.description && (
                        <span className="text-muted-foreground/80 text-[11px]">
                          {stage.description}
                        </span>
                      )}
                    </div>
                  </TraceLine>
                </div>
              );
            })}
          </TraceCollapsibleContent>
        </TraceCollapsible>
      </Trace>
    </div>
  );
}
