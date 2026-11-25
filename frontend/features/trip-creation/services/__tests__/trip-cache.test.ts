import { beforeEach, describe, expect, it } from 'vitest';

import {
  clearGuestSessionCaches,
  getCachedTripList,
  getCachedTripWorkspace,
  invalidateTripCache,
  removeTripFromCache,
  setCachedTripList,
  setCachedTripWorkspace,
} from '../trip-cache';
import {
  formatTripDisplayName,
  mapTripListResponse,
} from '../trip-mapping';
import {
  sanitizePostLoginRedirect,
  sectionToWorkspaceView,
  workspaceHref,
} from '../../types';
import type { ApiTripState } from '../../types/api';

function makeTripState(
  tripId: string,
  guestSessionId: string,
  destination: string,
  departure: string
): ApiTripState {
  return {
    trip: {
      id: tripId,
      guest_session_id: guestSessionId,
      status: 'collecting',
      lifecycle_status: 'active',
      display_name: `${departure} to ${destination}`,
      requirements: {
        destination,
        departure_location: departure,
        duration_days: 4,
        travel_dates: null,
        travellers: 2,
        budget: null,
        interests: null,
        travel_style: null,
        accommodation_preference: null,
        special_requirements: null,
      },
      missing_required_fields: [],
      created_at: '2026-11-01T10:00:00Z',
      updated_at: '2026-11-02T10:00:00Z',
      confirmed_at: null,
      guest_session_expires_at: '2026-12-01T10:00:00Z',
    },
    messages: [
      {
        id: `msg-${tripId}`,
        role: 'assistant',
        content: `Planning ${destination}`,
        created_at: '2026-11-01T10:00:00Z',
      },
    ],
    next_question: null,
    ai_notice: null,
    active_proposal: null,
  };
}

describe('multi-trip cache isolation and route helpers', () => {
  beforeEach(() => {
    clearGuestSessionCaches();
  });

  it('isolates trip workspaces by (guestSessionId, tripId)', () => {
    const sessionA = '11111111-1111-1111-1111-111111111111';
    const sessionB = '22222222-2222-2222-2222-222222222222';
    const trip1 = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
    const trip2 = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';

    setCachedTripWorkspace(sessionA, trip1, {
      tripState: makeTripState(trip1, sessionA, 'Delhi', 'Mumbai'),
    });
    setCachedTripWorkspace(sessionA, trip2, {
      tripState: makeTripState(trip2, sessionA, 'Goa', 'Pune'),
    });
    setCachedTripWorkspace(sessionB, trip1, {
      tripState: makeTripState(trip1, sessionB, 'Tokyo', 'Seoul'),
    });

    expect(
      getCachedTripWorkspace(sessionA, trip1)?.tripState.trip.requirements
        .destination
    ).toBe('Delhi');
    expect(
      getCachedTripWorkspace(sessionA, trip2)?.tripState.trip.requirements
        .destination
    ).toBe('Goa');
    expect(
      getCachedTripWorkspace(sessionB, trip1)?.tripState.trip.requirements
        .destination
    ).toBe('Tokyo');
  });

  it('removes deleted or invalidated trips without touching siblings or other sessions', () => {
    const sessionA = '11111111-1111-1111-1111-111111111111';
    const sessionB = '22222222-2222-2222-2222-222222222222';
    const trip1 = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
    const trip2 = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';

    setCachedTripWorkspace(sessionA, trip1, {
      tripState: makeTripState(trip1, sessionA, 'Delhi', 'Mumbai'),
    });
    setCachedTripWorkspace(sessionA, trip2, {
      tripState: makeTripState(trip2, sessionA, 'Goa', 'Pune'),
    });
    setCachedTripWorkspace(sessionB, trip2, {
      tripState: makeTripState(trip2, sessionB, 'Kyoto', 'Osaka'),
    });

    setCachedTripList(
      sessionA,
      mapTripListResponse({
        trips: [
          {
            id: trip1,
            guest_session_id: sessionA,
            display_name: 'Mumbai to Delhi',
            status: 'collecting',
            lifecycle_status: 'active',
            departure_location: 'Mumbai',
            destination: 'Delhi',
            travel_dates: null,
            duration_days: 4,
            travellers: 2,
            budget: null,
            destination_image_url: null,
            has_research: false,
            has_itinerary: false,
            finalized_version_number: null,
            created_at: '2026-11-01T10:00:00Z',
            updated_at: '2026-11-02T10:00:00Z',
          },
          {
            id: trip2,
            guest_session_id: sessionA,
            display_name: 'Pune to Goa',
            status: 'confirmed',
            lifecycle_status: 'completed',
            departure_location: 'Pune',
            destination: 'Goa',
            travel_dates: null,
            duration_days: 3,
            travellers: 2,
            budget: null,
            destination_image_url: null,
            has_research: true,
            has_itinerary: true,
            finalized_version_number: 1,
            created_at: '2026-10-01T10:00:00Z',
            updated_at: '2026-10-05T10:00:00Z',
          },
        ],
        total: 2,
        active_count: 1,
        older_count: 1,
      })
    );

    removeTripFromCache(sessionA, trip1);

    expect(getCachedTripWorkspace(sessionA, trip1)).toBeNull();
    expect(getCachedTripWorkspace(sessionA, trip2)).not.toBeNull();
    expect(getCachedTripList(sessionA)?.trips.map((t) => t.id)).toEqual([
      trip2,
    ]);

    invalidateTripCache(sessionA, trip2);
    expect(getCachedTripWorkspace(sessionA, trip2)).toBeNull();
    expect(getCachedTripWorkspace(sessionB, trip2)).not.toBeNull();

    clearGuestSessionCaches(sessionA);
    expect(getCachedTripList(sessionA)).toBeNull();
    expect(getCachedTripWorkspace(sessionB, trip2)).not.toBeNull();
  });

  it('builds trip-scoped workspace URLs and validates sections', () => {
    const tripId = '12345678-1234-1234-1234-1234567890ab';
    expect(workspaceHref('overview', tripId)).toBe(
      `/trips/${tripId}/assistant`
    );
    expect(workspaceHref('research', tripId)).toBe(
      `/trips/${tripId}/research`
    );
    expect(workspaceHref('attractions', tripId)).toBe(
      `/trips/${tripId}/attractions`
    );
    expect(workspaceHref('itinerary', tripId)).toBe(
      `/trips/${tripId}/itinerary`
    );
    expect(workspaceHref('budget', tripId)).toBe(`/trips/${tripId}/budget`);

    expect(sectionToWorkspaceView('assistant')).toBe('overview');
    expect(sectionToWorkspaceView('research')).toBe('research');
    expect(sectionToWorkspaceView('invalid')).toBeNull();
  });

  it('derives trip display names accurately without inventing placeholder locations', () => {
    expect(formatTripDisplayName('Mumbai', 'Delhi')).toBe('Mumbai to Delhi');
    expect(formatTripDisplayName(null, 'Japan')).toBe('Japan');
    expect(formatTripDisplayName(null, null)).toBe('Untitled draft trip');
  });

  it('sanitizes post-login redirect targets to prevent open redirects or login loops', () => {
    expect(sanitizePostLoginRedirect(null)).toBe('/my-trips');
    expect(sanitizePostLoginRedirect('/trips/abc/research')).toBe(
      '/trips/abc/research'
    );
    expect(sanitizePostLoginRedirect('/login?next=/my-trips')).toBe(
      '/my-trips'
    );
    expect(sanitizePostLoginRedirect('//evil.example.com')).toBe('/my-trips');
    expect(sanitizePostLoginRedirect('https://evil.example.com')).toBe(
      '/my-trips'
    );
  });
});
