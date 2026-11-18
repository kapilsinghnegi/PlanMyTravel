'use client';

import type { ResearchActivityStep, ResearchRun } from '../types/research';
import { deriveResearchActivity } from '../types/research';
import {
  Message,
  MessageAvatar,
  MessageContent,
} from '@/components/ui/message';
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
import { Spinner } from '@/components/ui/spinner';
import { Circle, CircleAlert, CircleCheck, Compass } from 'lucide-react';

interface ResearchActivityProps {
  run: ResearchRun;
}

function stepIcon(step: ResearchActivityStep) {
  switch (step.status) {
    case 'completed':
      return <CircleCheck />;
    case 'running':
      return <Spinner />;
    case 'failed':
      return <CircleAlert />;
    default:
      return <Circle />;
  }
}

function stepStatus(step: ResearchActivityStep) {
  switch (step.status) {
    case 'running':
      return 'running' as const;
    case 'failed':
      return 'error' as const;
    case 'pending':
      return 'pending' as const;
    default:
      return undefined;
  }
}

function activityTitle(run: ResearchRun): string {
  if (run.status === 'failed') {
    return 'Research stopped';
  }
  if (run.status === 'completed') {
    return 'Researched your trip';
  }
  return 'Researching your trip';
}

export function ResearchActivity({ run }: ResearchActivityProps) {
  const steps = deriveResearchActivity(run.stages, run.status);
  const completed = steps.filter((step) => step.status === 'completed').length;
  const failedStep = steps.findIndex((step) => step.status === 'failed');
  const isRunning = run.status === 'running' || run.status === 'pending';
  const isFailed = run.status === 'failed';

  const description = isFailed
    ? failedStep >= 0
      ? `Stopped at step ${failedStep + 1} of ${steps.length}`
      : 'Could not finish'
    : `${completed} of ${steps.length} steps`;

  return (
    <Message align="start" className="min-w-0">
      <MessageAvatar className="bg-accent-soft text-accent size-8">
        <Compass size={16} />
      </MessageAvatar>
      <MessageContent className="min-w-0">
        <div className="border-border bg-card w-full max-w-xl rounded-2xl border px-3 py-2.5">
          <Trace>
            <TraceCollapsible defaultOpen={isFailed}>
              <TraceCollapsibleTrigger>
                <TraceLine status={isRunning ? 'running' : isFailed ? 'error' : undefined}>
                  <TraceIcon>
                    {isFailed ? <CircleAlert /> : <Compass />}
                  </TraceIcon>
                  <TraceTitle>{activityTitle(run)}</TraceTitle>
                  <TraceDescription>{description}</TraceDescription>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent>
                <Trace>
                  {steps.map((step) => (
                    <TraceLine key={step.id} status={stepStatus(step)}>
                      <TraceIcon>{stepIcon(step)}</TraceIcon>
                      <TraceTitle>{step.label}</TraceTitle>
                    </TraceLine>
                  ))}
                </Trace>
              </TraceCollapsibleContent>
            </TraceCollapsible>
          </Trace>
        </div>
      </MessageContent>
    </Message>
  );
}
