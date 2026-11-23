import { describe, expect, it } from 'vitest';
import {
  activityTypeLabel,
  formatActivityDuration,
  formatActivityTime,
  mapActivityResponse,
  mapAttractionCandidateResponse,
  mapDayResponse,
  mapItineraryComparisonResponse,
  mapItineraryJobResponse,
  mapItineraryProposalResponse,
  mapItineraryResponse,
  mapVersionSummary,
} from '../itinerary-mapping';
import type {
  ApiActivityResponse,
  ApiDayResponse,
  ApiItineraryResponse,
  ApiItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';

describe('itinerary mapping', () => {
  it('maps activity response correctly', () => {
    const apiActivity: ApiActivityResponse = {
      id: 'act-1',
      day_id: 'day-1',
      order_index: 0,
      title: 'Senso-ji Temple',
      description: 'Ancient Buddhist temple',
      activity_type: 'attraction',
      start_time: '09:00',
      end_time: '11:00',
      duration_minutes: 120,
      location_name: 'Asakusa',
      location_address: '2 Chome-3-1 Asakusa',
      latitude: 35.7148,
      longitude: 139.7967,
      cost_amount: 0,
      currency: 'JPY',
      source_evidence_ids: ['src-1'],
      is_custom: false,
      is_manually_edited: true,
      metadata: { tip: 'Go early' },
      created_at: '2026-11-24T00:00:00Z',
      updated_at: '2026-11-24T00:00:00Z',
    };

    const mapped = mapActivityResponse(apiActivity);
    expect(mapped.id).toBe('act-1');
    expect(mapped.dayId).toBe('day-1');
    expect(mapped.orderIndex).toBe(0);
    expect(mapped.title).toBe('Senso-ji Temple');
    expect(mapped.activityType).toBe('attraction');
    expect(mapped.isManuallyEdited).toBe(true);
    expect(mapped.metadata).toEqual({ tip: 'Go early' });
  });

  it('maps day and itinerary responses correctly', () => {
    const apiDay: ApiDayResponse = {
      id: 'day-1',
      itinerary_id: 'itin-1',
      day_number: 1,
      date: '2026-04-10',
      title: 'Historical Tour',
      description: 'Morning in Asakusa',
      notes: 'Wear comfortable shoes',
      activity_count: 1,
      activities: [
        {
          id: 'act-1',
          day_id: 'day-1',
          order_index: 0,
          title: 'Walk',
          description: null,
          activity_type: 'activity',
          start_time: null,
          end_time: null,
          duration_minutes: null,
          location_name: null,
          location_address: null,
          latitude: null,
          longitude: null,
          cost_amount: null,
          currency: null,
          source_evidence_ids: [],
          is_custom: false,
          is_manually_edited: false,
          metadata: {},
          created_at: '2026-11-24T00:00:00Z',
          updated_at: '2026-11-24T00:00:00Z',
        },
      ],
      created_at: '2026-11-24T00:00:00Z',
      updated_at: '2026-11-24T00:00:00Z',
    };

    const apiItinerary: ApiItineraryResponse = {
      id: 'itin-1',
      trip_id: 'trip-1',
      version_number: 1,
      is_active: true,
      status: 'draft',
      title: 'Tokyo Trip',
      description: 'Full itinerary',
      total_cost: 300,
      currency: 'USD',
      days_count: 1,
      activities_count: 1,
      days: [apiDay],
      generation_metadata: { model: 'groq' },
      created_at: '2026-11-24T00:00:00Z',
      updated_at: '2026-11-24T00:00:00Z',
    };

    const mappedDay = mapDayResponse(apiDay);
    expect(mappedDay.title).toBe('Historical Tour');
    expect(mappedDay.activities).toHaveLength(1);

    const mapped = mapItineraryResponse(apiItinerary);
    expect(mapped.id).toBe('itin-1');
    expect(mapped.versionNumber).toBe(1);
    expect(mapped.isActive).toBe(true);
    expect(mapped.daysCount).toBe(1);
    expect(mapped.activitiesCount).toBe(1);
    expect(mapped.days[0].title).toBe('Historical Tour');
    expect(mapped.days[0].activities[0].title).toBe('Walk');
  });

  it('maps version summary correctly', () => {
    const summary: ApiItineraryVersionSummary = {
      id: 'itin-2',
      trip_id: 'trip-1',
      version_number: 2,
      is_active: true,
      status: 'published',
      title: 'Tokyo Revised',
      days_count: 3,
      activities_count: 8,
      total_cost: 500,
      currency: 'USD',
      created_at: '2026-11-24T00:00:00Z',
      updated_at: '2026-11-24T00:00:00Z',
    };

    const mapped = mapVersionSummary(summary);
    expect(mapped.versionNumber).toBe(2);
    expect(mapped.status).toBe('published');
    expect(mapped.activitiesCount).toBe(8);
  });

  it('formats activity duration and time safely', () => {
    expect(formatActivityDuration(null)).toBeNull();
    expect(formatActivityDuration(0)).toBeNull();
    expect(formatActivityDuration(45)).toBe('45m');
    expect(formatActivityDuration(60)).toBe('1h');
    expect(formatActivityDuration(150)).toBe('2h 30m');

    expect(formatActivityTime('09:00', '11:30')).toBe('09:00 – 11:30');
    expect(formatActivityTime('09:00', null)).toBe('09:00');
    expect(formatActivityTime(null, '12:00')).toBe('12:00');
    expect(formatActivityTime(null, null)).toBeNull();
  });

  it('returns human-readable labels for activity types', () => {
    expect(activityTypeLabel('attraction')).toBe('Attraction');
    expect(activityTypeLabel('meal')).toBe('Dining');
    expect(activityTypeLabel('transport')).toBe('Transit');
    expect(activityTypeLabel('lodging')).toBe('Stay');
    expect(activityTypeLabel('relaxation')).toBe('Leisure');
    expect(activityTypeLabel('custom')).toBe('Custom');
    expect(activityTypeLabel('activity')).toBe('Activity');
  });

  it('maps attraction candidates and generation jobs correctly', () => {
    const candidate = mapAttractionCandidateResponse({
      id: 'c-1',
      name: 'Eiffel Tower',
      category: 'Landmark',
      description: 'Iconic tower',
      image_url: 'https://images.unsplash.com/photo-1',
      image_source_name: 'Unsplash',
      image_license: 'Unsplash License',
      selection_state: 'must_visit',
      match_reasons: ['Famous landmark'],
    });

    expect(candidate.id).toBe('c-1');
    expect(candidate.name).toBe('Eiffel Tower');
    expect(candidate.selectionState).toBe('must_visit');
    expect(candidate.imageUrl).toBe('https://images.unsplash.com/photo-1');
    expect(candidate.imageSourceName).toBe('Unsplash');

    const job = mapItineraryJobResponse({
      id: 'job-1',
      trip_id: 'trip-1',
      status: 'awaiting_attraction_review',
      shortlist: [
        {
          id: 'c-1',
          name: 'Eiffel Tower',
          category: 'Landmark',
          description: 'Iconic tower',
        },
      ],
      user_selections: { 'c-1': 'must_visit' },
      created_at: '2026-11-24T00:00:00Z',
      updated_at: '2026-11-24T00:00:00Z',
    });

    expect(job.id).toBe('job-1');
    expect(job.status).toBe('awaiting_attraction_review');
    expect(job.shortlist).toHaveLength(1);
    expect(job.shortlist[0].id).toBe('c-1');
    expect(job.userSelections).toEqual({ 'c-1': 'must_visit' });
  });

  it('maps proposals, version history metadata, and comparisons correctly', () => {
    const proposal = mapItineraryProposalResponse({
      id: 'prop-1',
      trip_id: 'trip-1',
      base_itinerary_id: 'itin-1',
      base_version_number: 1,
      status: 'pending',
      user_request: 'Add museum',
      operations: [],
      affected_days: [1],
      explanation: 'Added museum',
      preview_diff: { items: [], day_changes: [], metadata_changes: [] },
      budget_impact: {
        before_total: 100,
        after_total: 120,
        delta: 20,
        currency: 'USD',
        budget_limit: 400,
        within_budget_before: true,
        within_budget_after: true,
        completeness_status: 'partial',
      },
      travel_time_impact: {
        before_total_minutes: 10,
        after_total_minutes: 25,
        delta_minutes: 15,
        affected_days: [1],
      },
      validation_results: { is_valid: true, warnings: [], errors: [] },
      manual_conflicts: [],
      created_at: '2026-11-26T00:00:00Z',
      updated_at: '2026-11-26T00:00:00Z',
    });

    expect(proposal.baseVersionNumber).toBe(1);
    expect(proposal.budgetImpact.delta).toBe(20);
    expect(proposal.travelTimeImpact.delta_minutes).toBe(15);

    const cmp = mapItineraryComparisonResponse({
      base_version: {
        id: 'itin-1',
        trip_id: 'trip-1',
        version_number: 1,
        is_active: false,
        status: 'draft',
        title: 'v1',
        version_summary: 'Initial',
        days_count: 1,
        activities_count: 1,
        total_cost: 100,
        currency: 'USD',
        created_at: '2026-11-26T00:00:00Z',
        updated_at: '2026-11-26T00:00:00Z',
      },
      target_version: {
        id: 'itin-2',
        trip_id: 'trip-1',
        version_number: 2,
        is_active: true,
        status: 'finalized',
        title: 'v2',
        version_summary: 'Finalized',
        parent_version_number: 1,
        days_count: 1,
        activities_count: 2,
        total_cost: 120,
        currency: 'USD',
        created_at: '2026-11-26T00:00:00Z',
        updated_at: '2026-11-26T00:00:00Z',
      },
      diff: { items: [], day_changes: [], metadata_changes: [] },
      budget_impact: proposal.budgetImpact,
      travel_time_impact: proposal.travelTimeImpact,
    });

    expect(cmp.baseVersion.versionSummary).toBe('Initial');
    expect(cmp.targetVersion.parentVersionNumber).toBe(1);
    expect(cmp.targetVersion.status).toBe('finalized');
  });
});
