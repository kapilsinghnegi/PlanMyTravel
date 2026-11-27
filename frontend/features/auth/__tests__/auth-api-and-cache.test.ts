import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mockGetAuthenticatedBearerToken = vi.fn<
  (forceRefresh?: boolean) => Promise<string | null>
>();

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => ({ data: null, isPending: false }),
    token: vi.fn(),
  },
  getAuthenticatedBearerToken: (forceRefresh?: boolean) =>
    mockGetAuthenticatedBearerToken(forceRefresh),
  clearAuthTokenCache: vi.fn(),
}));

import {
  claimGuestTrips,
  clearGuestSessionId,
  createTrip,
  ensureServerGuestSession,
  listTrips,
  previewGuestTripsForClaim,
  userFacingApiError,
  TripApiError,
} from '@/features/trip-creation/services/trip-api';
import {
  buildCacheOwnerKey,
  clearAllTripCaches,
  getCachedTripList,
  getCachedTripWorkspace,
  setCachedTripList,
  setCachedTripWorkspace,
} from '@/features/trip-creation/services/trip-cache';
import type { ApiTripState } from '@/features/trip-creation/types/api';

function makeState(tripId: string, destination: string): ApiTripState {
  return {
    trip: {
      id: tripId,
      guest_session_id: null,
      owner_user_id: 'user-1',
      ownership_mode: 'user',
      status: 'collecting',
      lifecycle_status: 'active',
      display_name: destination,
      requirements: {
        destination,
        departure_location: 'Mumbai',
        duration_days: 3,
        travel_dates: null,
        travellers: 1,
        budget: null,
        interests: null,
        travel_style: null,
        accommodation_preference: null,
        special_requirements: null,
      },
      missing_required_fields: [],
      created_at: '2026-11-30T10:00:00Z',
      updated_at: '2026-11-30T10:00:00Z',
      confirmed_at: null,
      guest_session_expires_at: null,
    },
    messages: [],
    next_question: null,
    ai_notice: null,
    active_proposal: null,
  };
}

describe('auth API header routing and token refresh', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    mockGetAuthenticatedBearerToken.mockReset();
    clearAllTripCaches();
    clearGuestSessionId();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('sends Bearer JWT without X-Guest-Session-Id when authenticated', async () => {
    mockGetAuthenticatedBearerToken.mockResolvedValue('eyJ.signed.jwt');
    const fetchSpy = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        trips: [],
        total: 0,
        active_count: 0,
        older_count: 0,
      }),
    });
    global.fetch = fetchSpy;

    await listTrips('stale-guest-id');

    const [, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer eyJ.signed.jwt');
    expect(headers['X-Guest-Session-Id']).toBeUndefined();
  });

  it('retries once with refreshed JWT after a 401 response', async () => {
    mockGetAuthenticatedBearerToken
      .mockResolvedValueOnce('eyJ.stale.jwt')
      .mockResolvedValueOnce('eyJ.fresh.jwt');

    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        text: async () => JSON.stringify({ error: { message: 'Expired' } }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          trips: [],
          total: 0,
          active_count: 0,
          older_count: 0,
        }),
      });
    global.fetch = fetchSpy;

    await listTrips(null);

    expect(mockGetAuthenticatedBearerToken).toHaveBeenNthCalledWith(1, false);
    expect(mockGetAuthenticatedBearerToken).toHaveBeenNthCalledWith(2, true);
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const secondHeaders = (fetchSpy.mock.calls[1][1] as RequestInit)
      .headers as Record<string, string>;
    expect(secondHeaders.Authorization).toBe('Bearer eyJ.fresh.jwt');
  });

  it('uses credentials: include and attaches X-CSRF-Token without X-Guest-Session-Id for guest writes', async () => {
    mockGetAuthenticatedBearerToken.mockResolvedValue(null);
    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers(),
        json: async () => ({
          active: false,
          guest_session_id: null,
          csrf_token: null,
          expires_at: null,
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers({ 'X-CSRF-Token': 'csrf-secret-1' }),
        json: async () => ({
          active: true,
          guest_session_id: 'guest-123',
          csrf_token: 'csrf-secret-1',
          expires_at: '2027-01-01T00:00:00Z',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers(),
        json: async () => ({
          trip: { id: 'trip-1', guest_session_id: 'guest-123' },
          messages: [],
          next_question: null,
        }),
      });
    global.fetch = fetchSpy;

    const session = await ensureServerGuestSession();
    expect(session.guest_session_id).toBe('guest-123');

    await createTrip();

    const [, init] = fetchSpy.mock.calls[2] as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(init.credentials).toBe('include');
    expect(headers.Authorization).toBeUndefined();
    expect(headers['X-Guest-Session-Id']).toBeUndefined();
    expect(headers['X-CSRF-Token']).toBe('csrf-secret-1');
    expect(JSON.parse(String(init.body))).toEqual({});
  });

  it('calls guest trip preview and claim endpoints with Bearer JWT, credentials: include, and empty body', async () => {
    mockGetAuthenticatedBearerToken.mockResolvedValue('eyJ.user.jwt');
    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers(),
        json: async () => ({
          claimable_count: 1,
          already_claimed_count: 0,
          trips: [],
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers(),
        json: async () => ({
          claimed_count: 1,
          already_claimed_or_unavailable: 0,
          remaining_guest_trips: 0,
          claimed_trip_ids: ['t1'],
          message: 'Claimed 1 guest trip.',
        }),
      });
    global.fetch = fetchSpy;

    const preview = await previewGuestTripsForClaim('guest-abc');
    const claim = await claimGuestTrips('guest-abc');

    expect(preview.claimable_count).toBe(1);
    expect(claim.claimed_trip_ids).toEqual(['t1']);

    const [previewUrl, previewInit] = fetchSpy.mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect(previewUrl).toContain('/api/v1/auth/guest-trips/preview');
    expect(previewInit.credentials).toBe('include');
    expect(JSON.parse(String(previewInit.body))).toEqual({});

    const [claimUrl, claimInit] = fetchSpy.mock.calls[1] as [
      string,
      RequestInit,
    ];
    expect(claimUrl).toContain('/api/v1/auth/claim-guest-trips');
    expect(claimInit.credentials).toBe('include');
    expect(JSON.parse(String(claimInit.body))).toEqual({});

    expect(
      userFacingApiError(new TripApiError('Too fast', 429, 'rate_limit_exceeded'))
    ).toContain('too quickly');
  });
});

describe('multi-user and guest cache isolation', () => {
  beforeEach(() => {
    clearAllTripCaches();
  });

  it('separates caches between user A, user B, and guest sessions and wipes on logout', () => {
    const keyUserA = buildCacheOwnerKey({ userId: 'user-a' });
    const keyUserB = buildCacheOwnerKey({ userId: 'user-b' });
    const keyGuest = buildCacheOwnerKey({ guestSessionId: 'guest-1' });

    expect(keyUserA).toBe('user:user-a');
    expect(keyUserB).toBe('user:user-b');
    expect(keyGuest).toBe('guest:guest-1');

    setCachedTripWorkspace(keyUserA, 'trip-1', {
      tripState: makeState('trip-1', 'Kyoto'),
    });
    setCachedTripWorkspace(keyUserB, 'trip-1', {
      tripState: makeState('trip-1', 'Lisbon'),
    });
    setCachedTripWorkspace(keyGuest, 'trip-1', {
      tripState: makeState('trip-1', 'Goa'),
    });

    setCachedTripList(keyUserA, {
      trips: [],
      total: 1,
      activeCount: 1,
      olderCount: 0,
    });

    expect(
      getCachedTripWorkspace(keyUserA, 'trip-1')?.tripState.trip.display_name
    ).toBe('Kyoto');
    expect(
      getCachedTripWorkspace(keyUserB, 'trip-1')?.tripState.trip.display_name
    ).toBe('Lisbon');
    expect(
      getCachedTripWorkspace(keyGuest, 'trip-1')?.tripState.trip.display_name
    ).toBe('Goa');
    expect(getCachedTripList(keyUserB)).toBeNull();

    clearAllTripCaches();
    expect(getCachedTripWorkspace(keyUserA, 'trip-1')).toBeNull();
    expect(getCachedTripWorkspace(keyUserB, 'trip-1')).toBeNull();
    expect(getCachedTripWorkspace(keyGuest, 'trip-1')).toBeNull();
  });
});
