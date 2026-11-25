'use client';

import {
  notify,
  sanitizeErrorForNotification,
  sanitizeNotificationText,
  type NotificationCenter,
} from '@/lib/notifications';
import type { ResearchJob, ResearchState } from '@/features/trip-creation/types';
import type {
  Itinerary,
  ItineraryJob,
} from '@/features/trip-creation/types/itinerary';

const CATEGORY_LABELS: Record<string, string> = {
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

function formatCategoryName(category?: string | null): string {
  if (!category) return 'Section';
  const key = category.trim().toLowerCase();
  return CATEGORY_LABELS[key] ?? `${key.charAt(0).toUpperCase()}${key.slice(1).replace(/_/g, ' ')}`;
}

interface ResearchBaseline {
  initialized: boolean;
  jobs: Map<string, string>;
}

interface ItineraryJobBaseline {
  initialized: boolean;
  jobs: Map<string, string>;
}

const researchBaselines = new Map<string, ResearchBaseline>();
const itineraryJobBaselines = new Map<string, ItineraryJobBaseline>();

function getOrCreateResearchBaseline(tripId: string): ResearchBaseline {
  let baseline = researchBaselines.get(tripId);
  if (!baseline) {
    baseline = { initialized: false, jobs: new Map() };
    researchBaselines.set(tripId, baseline);
  }
  return baseline;
}

function getOrCreateItineraryBaseline(tripId: string): ItineraryJobBaseline {
  let baseline = itineraryJobBaselines.get(tripId);
  if (!baseline) {
    baseline = { initialized: false, jobs: new Map() };
    itineraryJobBaselines.set(tripId, baseline);
  }
  return baseline;
}

export function resetOperationNotificationsForTests(): void {
  researchBaselines.clear();
  itineraryJobBaselines.clear();
  notify.clearHistory();
}

export function clearOperationNotificationsForSession(tripId?: string): void {
  if (tripId) {
    researchBaselines.delete(tripId);
    itineraryJobBaselines.delete(tripId);
    return;
  }
  researchBaselines.clear();
  itineraryJobBaselines.clear();
  notify.clearHistory();
}

export function notifyTripLifecycleUpdated(
  displayName: string,
  lifecycleStatus: 'active' | 'completed' | 'archived',
  tripId: string,
  sink: NotificationCenter = notify
): void {
  const title =
    lifecycleStatus === 'completed'
      ? 'Trip marked completed'
      : lifecycleStatus === 'archived'
        ? 'Trip archived'
        : 'Trip reopened';
  sink.success({
    title,
    description: displayName,
    dedupeKey: `trip:lifecycle:${tripId}:${lifecycleStatus}:${Date.now()}`,
  });
}

export function notifyTripDeleted(
  displayName: string,
  tripId: string,
  sink: NotificationCenter = notify
): void {
  sink.success({
    title: 'Trip deleted',
    description: displayName,
    dedupeKey: `trip:delete:${tripId}`,
  });
}

export function notifySignedOut(sink: NotificationCenter = notify): void {
  sink.info({
    title: 'Signed out',
    description: 'Your session cache has been cleared.',
    dedupeKey: `session:signed-out:${Date.now()}`,
  });
}

export function notifyResearchStarted(
  job: ResearchJob,
  sink: NotificationCenter = notify
): void {
  const baseline = getOrCreateResearchBaseline(job.tripId);
  baseline.initialized = true;
  baseline.jobs.set(job.id, job.status);

  if (job.runType === 'category_retry' && job.targetCategory) {
    const label = formatCategoryName(job.targetCategory);
    sink.info({
      title: `Refreshing ${label.toLowerCase()}`,
      description: 'Previous results remain available until the update completes.',
      dedupeKey: `research:started:${job.id}`,
    });
    return;
  }

  const isRefresh = Boolean(job.previousResultId);
  sink.info({
    title: isRefresh ? 'Refreshing research' : 'Research has started',
    description: isRefresh
      ? 'Previous results remain visible while refreshing.'
      : 'Gathering destination highlights, attractions, stays, and transport options.',
    dedupeKey: `research:started:${job.id}`,
  });
}

export function notifyResearchStartFailed(
  error: unknown,
  context: { category?: string | null; isRefresh?: boolean } = {},
  sink: NotificationCenter = notify
): void {
  const label = context.category
    ? formatCategoryName(context.category).toLowerCase()
    : null;
  const title = label
    ? `Could not start ${label} refresh`
    : context.isRefresh
      ? 'Could not refresh research'
      : 'Could not start research';
  sink.error({
    title,
    description: sanitizeErrorForNotification(error),
  });
}

function emitResearchOutcomeForJob(
  job: ResearchJob,
  research: ResearchState,
  sink: NotificationCenter
): void {
  const isCategoryRetry =
    job.runType === 'category_retry' && Boolean(job.targetCategory);
  const categoryName = formatCategoryName(job.targetCategory);

  if (job.status === 'failed') {
    const safeReason = sanitizeNotificationText(
      job.failureReason,
      'Please try again in a moment.'
    );
    if (isCategoryRetry) {
      sink.error({
        title: `Could not refresh ${categoryName.toLowerCase()}`,
        description: research.result
          ? `${safeReason} Your previous results are still available.`
          : safeReason,
        dedupeKey: `research:failed:${job.id}`,
      });
      return;
    }

    if (job.previousResultId || research.result) {
      sink.warning({
        title: 'Refresh failed. Your previous research is still available',
        description: safeReason,
        dedupeKey: `research:failed:${job.id}`,
      });
      return;
    }

    sink.error({
      title: 'Research could not be completed',
      description: safeReason,
      dedupeKey: `research:failed:${job.id}`,
    });
    return;
  }

  if (job.status !== 'completed') {
    return;
  }

  if (isCategoryRetry && job.targetCategory) {
    const catStatus = research.result?.categoryStatuses?.find(
      (c) => c.category === job.targetCategory
    );
    if (catStatus?.status === 'failed') {
      sink.warning({
        title: `${categoryName} could not be refreshed completely`,
        description:
          sanitizeNotificationText(catStatus.message) ||
          'You can try refreshing this section again.',
        dedupeKey: `research:cat-partial:${job.id}`,
      });
      return;
    }
    sink.success({
      title: `${categoryName} research updated`,
      dedupeKey: `research:complete:${job.id}`,
    });
    return;
  }

  const isPartial =
    research.result?.completenessStatus === 'partial' ||
    research.result?.synthesisStatus === 'incomplete';
  if (isPartial) {
    sink.warning({
      title: 'Research completed with some missing information',
      description: 'You can retry any incomplete section in Research.',
      dedupeKey: `research:partial:${job.id}`,
    });
    return;
  }

  if (job.previousResultId) {
    sink.success({
      title: 'Research updated successfully',
      dedupeKey: `research:complete:${job.id}`,
    });
    return;
  }

  sink.success({
    title: 'Research completed successfully',
    dedupeKey: `research:complete:${job.id}`,
  });
}

export function observeResearchState(
  tripId: string,
  research: ResearchState,
  options: { isHydration?: boolean; sink?: NotificationCenter } = {}
): void {
  const sink = options.sink ?? notify;
  const baseline = getOrCreateResearchBaseline(tripId);
  const candidates: ResearchJob[] = [];
  if (research.job) {
    candidates.push(research.job);
  }
  for (const activeJob of research.activeJobs ?? []) {
    if (!candidates.some((item) => item.id === activeJob.id)) {
      candidates.push(activeJob);
    }
  }

  if (!baseline.initialized || options.isHydration) {
    for (const item of candidates) {
      baseline.jobs.set(item.id, item.status);
    }
    baseline.initialized = true;
    return;
  }

  for (const item of candidates) {
    const prevStatus = baseline.jobs.get(item.id);
    if (prevStatus === item.status) {
      continue;
    }
    baseline.jobs.set(item.id, item.status);
    if (item.status === 'completed' || item.status === 'failed') {
      emitResearchOutcomeForJob(item, research, sink);
    }
  }
}

export function notifyItineraryGenerationStarted(
  job: ItineraryJob,
  sink: NotificationCenter = notify
): void {
  const baseline = getOrCreateItineraryBaseline(job.tripId);
  baseline.initialized = true;
  baseline.jobs.set(job.id, job.status);

  sink.info({
    title: 'Your itinerary is being generated',
    description: 'Building your day-by-day schedule.',
    dedupeKey: `itinerary:gen-start:${job.id}`,
  });
}

export function observeItineraryJob(
  tripId: string,
  job: ItineraryJob | null,
  options: { isHydration?: boolean; sink?: NotificationCenter } = {}
): void {
  const sink = options.sink ?? notify;
  const baseline = getOrCreateItineraryBaseline(tripId);

  if (!job) {
    baseline.initialized = true;
    return;
  }

  if (!baseline.initialized || options.isHydration) {
    baseline.jobs.set(job.id, job.status);
    baseline.initialized = true;
    return;
  }

  const prevStatus = baseline.jobs.get(job.id);
  if (prevStatus === job.status) {
    return;
  }
  baseline.jobs.set(job.id, job.status);

  if (job.status === 'completed') {
    sink.success({
      title: 'Your itinerary is ready',
      dedupeKey: `itinerary:gen-done:${job.id}`,
    });
    return;
  }

  if (job.status === 'failed') {
    sink.error({
      title: 'Could not generate itinerary',
      description: sanitizeNotificationText(
        job.lastError,
        'Your trip details are saved. Try generating again.'
      ),
      dedupeKey: `itinerary:gen-failed:${job.id}`,
    });
    return;
  }

  if (job.status === 'awaiting_attraction_review') {
    sink.info({
      title: 'Attraction shortlist ready for review',
      description: 'Confirm your must-visit places to finish generating.',
      dedupeKey: `itinerary:gen-review:${job.id}`,
    });
  }
}

export function notifyItineraryGenerationStartFailed(
  error: unknown,
  sink: NotificationCenter = notify
): void {
  sink.error({
    title: 'Could not start itinerary generation',
    description: sanitizeErrorForNotification(error),
  });
}

export function notifyCheckpointSaved(
  itinerary: Itinerary,
  checkpointCreated: boolean,
  dedupeToken?: string,
  sink: NotificationCenter = notify
): void {
  if (!checkpointCreated) {
    sink.info({
      title: 'No new changes to save',
      dedupeKey: dedupeToken
        ? `itinerary:checkpoint-noop:${itinerary.id}:${dedupeToken}`
        : undefined,
    });
    return;
  }
  sink.success({
    title: 'Version saved successfully',
    description: `Saved changes as v${itinerary.versionNumber}.`,
    dedupeKey: `itinerary:checkpoint:${itinerary.id}:${itinerary.versionNumber}`,
  });
}

export function notifyCheckpointSaveFailed(
  error: unknown,
  sink: NotificationCenter = notify
): void {
  sink.error({
    title: 'Could not save version',
    description: sanitizeErrorForNotification(error),
  });
}

export function notifyVersionRestored(
  restored: Itinerary,
  sink: NotificationCenter = notify
): void {
  sink.success({
    title: 'Version restored as a new draft',
    description: `Created Draft v${restored.versionNumber}.`,
    dedupeKey: `itinerary:restore:${restored.id}`,
  });
}

export function notifyVersionRestoreFailed(
  error: unknown,
  sink: NotificationCenter = notify
): void {
  sink.error({
    title: 'Could not restore version',
    description: sanitizeErrorForNotification(error),
  });
}

export function notifyVersionFinalizationChanged(
  updated: Itinerary,
  sink: NotificationCenter = notify
): void {
  if (updated.isCurrentlyFinalized) {
    sink.success({
      title: 'Itinerary version finalized',
      description: `Version v${updated.versionNumber} is now finalized.`,
      dedupeKey: `itinerary:finalize:${updated.id}:${updated.versionNumber}`,
    });
    return;
  }
  sink.info({
    title: 'Itinerary reopened as draft',
    description: `Version v${updated.versionNumber} can now be edited.`,
    dedupeKey: `itinerary:reopen:${updated.id}:${updated.versionNumber}`,
  });
}

export function notifyVersionFinalizationFailed(
  error: unknown,
  sink: NotificationCenter = notify
): void {
  sink.error({
    title: 'Could not update finalization status',
    description: sanitizeErrorForNotification(error),
  });
}

export function notifyProposalApproved(
  proposalId: string,
  versionNumber: number,
  checkpointCreated: boolean,
  sink: NotificationCenter = notify
): void {
  if (!checkpointCreated) {
    sink.info({
      title: 'Proposal applied with no net changes',
      dedupeKey: `itinerary:proposal-noop:${proposalId}`,
    });
    return;
  }
  sink.success({
    title: 'Itinerary changes applied',
    description: `Saved changes as Draft v${versionNumber}.`,
    dedupeKey: `itinerary:proposal-approved:${proposalId}:${versionNumber}`,
  });
}

export function notifyProposalApproveFailed(
  error: unknown,
  sink: NotificationCenter = notify
): void {
  sink.error({
    title: 'Could not apply itinerary changes',
    description: sanitizeErrorForNotification(error),
  });
}
