import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  addItineraryActivity,
  approveItineraryProposal,
  compareItineraryVersions,
  createItinerary,
  createItineraryCheckpoint,
  createItineraryProposal,
  deleteItineraryActivity,
  exportItineraryVersion,
  finalizeItinerary,
  getActiveItinerary,
  getItineraryPublicationStatus,
  getLatestItineraryJob,
  listItineraryVersions,
  moveItineraryActivity,
  rejectItineraryProposal,
  reopenItinerary,
  reorderItineraryActivities,
  restoreItineraryVersion,
  reviseItineraryProposal,
  saveItineraryCheckpoint,
  startItineraryGeneration,
  submitAttractionReview,
  updateItinerary,
  updateItineraryActivity,
  updateItineraryDay,
} from '../trip-api';

describe('itinerary API client methods', () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('fetches active itinerary', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'itin-1',
        trip_id: 'trip-1',
        version_number: 1,
        is_active: true,
        status: 'draft',
        title: 'Tokyo',
        days_count: 1,
        activities_count: 0,
        days: [],
        generation_metadata: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const res = await getActiveItinerary('trip-1', 'guest-1');
    expect(res).not.toBeNull();
    expect(res?.id).toBe('itin-1');
    expect(res?.title).toBe('Tokyo');
  });

  it('creates itinerary with payload', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => ({
        id: 'itin-1',
        trip_id: 'trip-1',
        version_number: 1,
        is_active: true,
        status: 'draft',
        title: 'New Plan',
        days_count: 0,
        activities_count: 0,
        days: [],
        generation_metadata: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const res = await createItinerary('trip-1', 'guest-1', { title: 'New Plan' });
    expect(res.title).toBe('New Plan');
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/trips/trip-1/itineraries'),
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({
          'X-Guest-Session-Id': 'guest-1',
        }),
      })
    );
  });

  it('adds and updates activities', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => ({
        id: 'act-1',
        day_id: 'day-1',
        order_index: 0,
        title: 'Temple',
        activity_type: 'attraction',
        source_evidence_ids: [],
        is_custom: true,
        is_manually_edited: false,
        metadata: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const res = await addItineraryActivity('trip-1', 'itin-1', 1, 'guest-1', {
      title: 'Temple',
      activity_type: 'attraction',
    });
    expect(res.title).toBe('Temple');
  });

  it('lists versions and updates itinerary', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: 'itin-1',
          trip_id: 'trip-1',
          version_number: 1,
          is_active: true,
          status: 'draft',
          title: 'Tokyo',
          days_count: 1,
          activities_count: 1,
          total_cost: 100,
          currency: 'USD',
          created_at: '2026-11-24T00:00:00Z',
          updated_at: '2026-11-24T00:00:00Z',
        },
      ],
    });

    const versions = await listItineraryVersions('trip-1', 'guest-1');
    expect(versions).toHaveLength(1);
    expect(versions[0].version_number).toBe(1);

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'itin-1',
        trip_id: 'trip-1',
        version_number: 1,
        is_active: true,
        status: 'published',
        title: 'Tokyo Updated',
        days_count: 1,
        activities_count: 1,
        days: [],
        generation_metadata: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const updated = await updateItinerary('trip-1', 'itin-1', 'guest-1', {
      title: 'Tokyo Updated',
    });
    expect(updated.title).toBe('Tokyo Updated');

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'act-1',
        day_id: 'day-1',
        order_index: 0,
        title: 'Updated Temple',
        activity_type: 'attraction',
        source_evidence_ids: [],
        is_custom: true,
        is_manually_edited: true,
        metadata: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const updatedAct = await updateItineraryActivity(
      'trip-1',
      'itin-1',
      'act-1',
      'guest-1',
      { title: 'Updated Temple' }
    );
    expect(updatedAct.title).toBe('Updated Temple');
  });

  it('deletes activity with 204 response', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 204,
    });

    await expect(
      deleteItineraryActivity('trip-1', 'itin-1', 'act-1', 'guest-1')
    ).resolves.toBeUndefined();
  });

  it('reorders activities with list response', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: 'act-2',
          day_id: 'day-1',
          order_index: 0,
          title: 'Second',
          activity_type: 'activity',
          source_evidence_ids: [],
          is_custom: false,
          is_manually_edited: false,
          metadata: {},
          created_at: '2026-11-24T00:00:00Z',
          updated_at: '2026-11-24T00:00:00Z',
        },
      ],
    });

    const res = await reorderItineraryActivities(
      'trip-1',
      'itin-1',
      1,
      'guest-1',
      ['act-2', 'act-1']
    );
    expect(res).toHaveLength(1);
    expect(res[0].id).toBe('act-2');
  });

  it('manages background itinerary generation jobs and review', async () => {
    // 1. Start generation
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 202,
      json: async () => ({
        id: 'job-1',
        trip_id: 'trip-1',
        status: 'queued',
        itinerary_id: null,
        shortlist: [],
        user_selections: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const startRes = await startItineraryGeneration('trip-1', 'guest-1');
    expect(startRes.id).toBe('job-1');
    expect(startRes.status).toBe('queued');

    // 2. Get latest job
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'job-1',
        trip_id: 'trip-1',
        status: 'awaiting_attraction_review',
        itinerary_id: null,
        shortlist: [
          {
            id: 'c1',
            name: 'Tower',
            category: 'Landmark',
            description: 'View tower',
            selection_state: 'recommended',
          },
        ],
        user_selections: {},
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const latestRes = await getLatestItineraryJob('trip-1', 'guest-1');
    expect(latestRes).not.toBeNull();
    expect(latestRes?.status).toBe('awaiting_attraction_review');
    expect(latestRes?.shortlist).toHaveLength(1);
    expect(latestRes?.shortlist[0].name).toBe('Tower');

    // 3. Submit review
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'job-1',
        trip_id: 'trip-1',
        status: 'scheduling',
        itinerary_id: null,
        shortlist: [],
        user_selections: { c1: 'must_visit' },
        created_at: '2026-11-24T00:00:00Z',
        updated_at: '2026-11-24T00:00:00Z',
      }),
    });

    const reviewRes = await submitAttractionReview('trip-1', 'guest-1', 'job-1', {
      c1: 'must_visit',
    });
    expect(reviewRes.status).toBe('scheduling');
    expect(reviewRes.userSelections).toEqual({ c1: 'must_visit' });
  });

  it('calls unified editing, proposal approval, compare, restore, and finalization endpoints', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    });

    await updateItineraryDay('trip-1', 'itin-1', 1, 'guest-1', {
      title: 'Updated Day',
    });
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/trips/trip-1/itineraries/itin-1/days/1'),
      expect.objectContaining({ method: 'PATCH' })
    );

    await moveItineraryActivity('trip-1', 'itin-1', 'act-1', 'guest-1', {
      target_day_number: 2,
    });
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining(
        '/trips/trip-1/itineraries/itin-1/activities/act-1/move'
      ),
      expect.objectContaining({ method: 'POST' })
    );

    await compareItineraryVersions('trip-1', 'guest-1', 'v1', 'v2');
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining(
        '/trips/trip-1/itineraries/compare?base_id=v1&target_id=v2'
      ),
      expect.any(Object)
    );

    await saveItineraryCheckpoint('trip-1', 'itin-1', 'guest-1', {
      operations: [],
      expected_version_number: 2,
      idempotency_key: 'save-k1',
    });
    await getItineraryPublicationStatus('trip-1', 'guest-1');
    await exportItineraryVersion('trip-1', 'itin-1', 'guest-1');
    await createItineraryCheckpoint('trip-1', 'itin-1', 'guest-1', 'Save');
    await restoreItineraryVersion('trip-1', 'itin-1', 'guest-1', 2);
    await finalizeItinerary('trip-1', 'itin-1', 'guest-1', 2);
    await reopenItinerary('trip-1', 'itin-1', 'guest-1', 2);
    await createItineraryProposal('trip-1', 'guest-1', 'Add museum', 2);
    await approveItineraryProposal('trip-1', 'prop-1', 'guest-1', 2, {
      'act-1:title': 'allow_ai',
    });
    await rejectItineraryProposal('trip-1', 'prop-1', 'guest-1');
    await reviseItineraryProposal('trip-1', 'prop-1', 'guest-1', 'Keep afternoon free');

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/trips/trip-1/itineraries/proposals/prop-1/revise'),
      expect.objectContaining({ method: 'POST' })
    );
  });
});
