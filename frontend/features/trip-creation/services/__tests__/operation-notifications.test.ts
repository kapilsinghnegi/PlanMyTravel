import { beforeEach, describe, expect, it } from 'vitest';
import {
  createNotificationCenter,
  type NotificationEventPayload,
} from '@/lib/notifications';
import {
  notifyCheckpointSaved,
  notifyCheckpointSaveFailed,
  notifyItineraryGenerationStarted,
  notifyProposalApproved,
  notifyResearchStarted,
  notifyVersionFinalizationChanged,
  notifyVersionFinalizationFailed,
  notifyVersionRestored,
  notifyVersionRestoreFailed,
  observeItineraryJob,
  observeResearchState,
  resetOperationNotificationsForTests,
} from '../operation-notifications';
import type { ResearchJob, ResearchResult, ResearchState } from '../../types';
import type { Itinerary, ItineraryJob } from '../../types/itinerary';

function makeResearchJob(overrides: Partial<ResearchJob> = {}): ResearchJob {
  return {
    id: 'rjob-1',
    tripId: 'trip-1',
    status: 'processing',
    runType: 'full',
    targetCategory: null,
    previousResultId: null,
    createdAt: '2026-11-27T10:00:00Z',
    updatedAt: '2026-11-27T10:00:00Z',
    ...overrides,
  };
}

function makeResearchResult(
  overrides: Partial<ResearchResult> = {}
): ResearchResult {
  return {
    destination: 'Jaipur',
    overview: 'Pink City guide.',
    highlights: [],
    insights: [],
    attractions: [],
    localExperiences: [],
    transportation: { overview: 'Rail', options: [] },
    accommodation: { overview: 'Hotels', areas: [] },
    practicalInfo: {
      visa: null,
      safety: null,
      health: null,
      money: null,
      connectivity: null,
      localCustoms: null,
      bestTimeToVisit: null,
      packing: null,
      sourceIds: [],
    },
    budget: {
      currency: 'INR',
      totalEstimate: 21000,
      perPersonEstimate: 21000,
      breakdown: [],
      notes: [],
      statedBudget: null,
      withinBudget: true,
    },
    sources: [],
    synthesisStatus: 'complete',
    completenessStatus: 'complete',
    researchNotes: [],
    schemaVersion: '2.0',
    pricingDisclaimer: 'Estimated.',
    ...overrides,
  };
}

function makeItineraryJob(overrides: Partial<ItineraryJob> = {}): ItineraryJob {
  return {
    id: 'ijob-1',
    tripId: 'trip-1',
    status: 'queued',
    itineraryId: null,
    shortlist: [],
    userSelections: {},
    lastError: null,
    createdAt: '2026-11-27T10:00:00Z',
    updatedAt: '2026-11-27T10:00:00Z',
    ...overrides,
  };
}

function makeItinerary(overrides: Partial<Itinerary> = {}): Itinerary {
  return {
    id: 'itin-1',
    tripId: 'trip-1',
    versionNumber: 1,
    isActive: true,
    isHead: true,
    isCurrentlyFinalized: false,
    wasEverFinalized: false,
    status: 'draft',
    title: 'Jaipur Trip',
    description: null,
    totalCost: 21000,
    currency: 'INR',
    versionSummary: null,
    sourceType: 'initial_generation',
    sourceVersionId: null,
    parentVersionNumber: null,
    changeStats: {},
    finalizedAt: null,
    reopenedAt: null,
    daysCount: 3,
    activitiesCount: 5,
    days: [],
    generationMetadata: {},
    createdAt: '2026-11-27T10:00:00Z',
    updatedAt: '2026-11-27T10:00:00Z',
    ...overrides,
  };
}

describe('operation lifecycle notifications & deduplication', () => {
  beforeEach(() => {
    resetOperationNotificationsForTests();
  });

  it('does not replay historical research notifications on initial hydration', () => {
    const events: NotificationEventPayload[] = [];
    const sink = createNotificationCenter((p) => {
      events.push(p);
      return `n-${events.length}`;
    });

    const completedState: ResearchState = {
      job: makeResearchJob({ status: 'completed' }),
      result: makeResearchResult(),
    };

    observeResearchState('trip-1', completedState, { sink });
    observeResearchState('trip-1', completedState, { sink });
    expect(events).toHaveLength(0);
  });

  it('notifies once on first research completion, partial completion, refresh, failure, and category retries', () => {
    const events: NotificationEventPayload[] = [];
    const sink = createNotificationCenter((p) => {
      events.push(p);
      return `n-${events.length}`;
    });

    // Initial trip baseline has no job yet
    observeResearchState('trip-1', { job: null, result: null }, { sink });
    expect(events).toHaveLength(0);

    // 1. First research starts -> polling repeats -> completes
    const j1 = makeResearchJob({ id: 'rjob-1', status: 'pending' });
    notifyResearchStarted(j1, sink);
    observeResearchState('trip-1', { job: j1, result: null }, { sink });
    observeResearchState(
      'trip-1',
      { job: { ...j1, status: 'processing' }, result: null },
      { sink }
    );
    observeResearchState(
      'trip-1',
      {
        job: { ...j1, status: 'completed' },
        result: makeResearchResult({ completenessStatus: 'complete' }),
      },
      { sink }
    );
    // Repeated poll with same completed job ID does NOT duplicate
    observeResearchState(
      'trip-1',
      {
        job: { ...j1, status: 'completed' },
        result: makeResearchResult({ completenessStatus: 'complete' }),
      },
      { sink }
    );
    expect(events.map((e) => [e.type, e.title])).toEqual([
      ['info', 'Research has started'],
      ['success', 'Research completed successfully'],
    ]);

    // 2. Refresh finishes partially -> warning, NOT success
    const j2 = makeResearchJob({
      id: 'rjob-2',
      status: 'pending',
      previousResultId: 'res-1',
    });
    notifyResearchStarted(j2, sink);
    observeResearchState(
      'trip-1',
      {
        job: { ...j2, status: 'completed' },
        result: makeResearchResult({ completenessStatus: 'partial' }),
      },
      { sink }
    );
    expect(events[events.length - 1]).toMatchObject({
      type: 'warning',
      title: 'Research completed with some missing information',
    });

    // 3. Refresh fails while prior result remains -> warning explaining preservation
    const j3 = makeResearchJob({
      id: 'rjob-3',
      status: 'pending',
      previousResultId: 'res-1',
    });
    notifyResearchStarted(j3, sink);
    observeResearchState(
      'trip-1',
      {
        job: {
          ...j3,
          status: 'failed',
          failureReason: 'Temporary timeout.',
        },
        result: makeResearchResult(),
      },
      { sink }
    );
    expect(events[events.length - 1]).toMatchObject({
      type: 'warning',
      title: 'Refresh failed. Your previous research is still available',
    });

    // 4. Category retry succeeds
    const j4 = makeResearchJob({
      id: 'rjob-4',
      status: 'pending',
      runType: 'category_retry',
      targetCategory: 'attractions',
      previousResultId: 'res-1',
    });
    notifyResearchStarted(j4, sink);
    observeResearchState(
      'trip-1',
      {
        job: { ...j4, status: 'completed' },
        result: makeResearchResult({
          categoryStatuses: [
            {
              category: 'attractions',
              status: 'completed',
              message: null,
              optionCount: 4,
              lastResearchedAt: null,
            },
          ],
        }),
      },
      { sink }
    );
    expect(events.slice(-2).map((e) => [e.type, e.title])).toEqual([
      ['info', 'Refreshing attractions'],
      ['success', 'Attractions research updated'],
    ]);

    // 5. First-time research failure (no previous result)
    observeResearchState('trip-2', { job: null, result: null }, { sink });
    const j5 = makeResearchJob({
      id: 'rjob-5',
      tripId: 'trip-2',
      status: 'pending',
      previousResultId: null,
    });
    notifyResearchStarted(j5, sink);
    observeResearchState(
      'trip-2',
      { job: { ...j5, status: 'failed' }, result: null },
      { sink }
    );
    expect(events[events.length - 1]).toMatchObject({
      type: 'error',
      title: 'Research could not be completed',
    });
  });

  it('notifies itinerary generation and version operations once without replaying on remount', () => {
    const events: NotificationEventPayload[] = [];
    const sink = createNotificationCenter((p) => {
      events.push(p);
      return `n-${events.length}`;
    });

    // Initial mount hydration on an already completed trip stays silent
    observeItineraryJob(
      'trip-old',
      makeItineraryJob({ id: 'ijob-old', tripId: 'trip-old', status: 'completed' }),
      { sink }
    );
    expect(events).toHaveLength(0);

    // User starts a new itinerary job, switches tabs (remounting), then job completes
    const genJob = makeItineraryJob({ id: 'ijob-1', status: 'queued' });
    notifyItineraryGenerationStarted(genJob, sink);
    observeItineraryJob('trip-1', { ...genJob, status: 'scheduling' }, { sink });
    // Simulated remount fetch seeing same status
    observeItineraryJob('trip-1', { ...genJob, status: 'scheduling' }, { sink });
    // Completion
    observeItineraryJob('trip-1', { ...genJob, status: 'completed' }, { sink });
    // Repeated poll or another remount with completed job ID stays silent
    observeItineraryJob('trip-1', { ...genJob, status: 'completed' }, { sink });

    // Generation failure for a genuinely new job ID still fires
    const failJob = makeItineraryJob({ id: 'ijob-2', status: 'queued' });
    notifyItineraryGenerationStarted(failJob, sink);
    observeItineraryJob(
      'trip-1',
      { ...failJob, status: 'failed', lastError: 'Unable to schedule.' },
      { sink }
    );

    // Checkpoint, restore, finalize, reopen, and proposal approval
    const v2 = makeItinerary({ id: 'itin-2', versionNumber: 2 });
    notifyCheckpointSaved(v2, true, 'save-1', sink);
    notifyCheckpointSaved(v2, true, 'save-1', sink); // deduplicated
    notifyCheckpointSaveFailed(new Error('boom'), sink);

    const v3 = makeItinerary({ id: 'itin-3', versionNumber: 3 });
    notifyVersionRestored(v3, sink);
    notifyVersionRestoreFailed(new Error('boom'), sink);

    notifyVersionFinalizationChanged(
      makeItinerary({
        id: 'itin-3',
        versionNumber: 3,
        isCurrentlyFinalized: true,
        status: 'finalized',
      }),
      sink
    );
    notifyVersionFinalizationChanged(
      makeItinerary({
        id: 'itin-3',
        versionNumber: 3,
        isCurrentlyFinalized: false,
        status: 'reopened',
      }),
      sink
    );
    notifyVersionFinalizationFailed(new Error('boom'), sink);
    notifyProposalApproved('prop-1', 4, true, sink);

    expect(events.map((e) => [e.type, e.title])).toEqual([
      ['info', 'Your itinerary is being generated'],
      ['success', 'Your itinerary is ready'],
      ['info', 'Your itinerary is being generated'],
      ['error', 'Could not generate itinerary'],
      ['success', 'Version saved successfully'],
      ['error', 'Could not save version'],
      ['success', 'Version restored as a new draft'],
      ['error', 'Could not restore version'],
      ['success', 'Itinerary version finalized'],
      ['info', 'Itinerary reopened as draft'],
      ['error', 'Could not update finalization status'],
      ['success', 'Itinerary changes applied'],
    ]);
  });
});
