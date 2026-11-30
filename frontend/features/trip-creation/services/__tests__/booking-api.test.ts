import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/client', () => ({
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-token-1'),
  clearAuthTokenCache: vi.fn(),
}));

import {
  createTripBooking,
  deleteTripBooking,
  getTripBookingReadiness,
  listTripBookings,
  syncTripBookings,
  TripApiError,
  updateTripBooking,
  userFacingApiError,
} from '../trip-api';

describe('booking API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lists bookings and readiness for a trip', async () => {
    const payload = {
      trip_id: 'trip-1',
      bookings: [],
      readiness: {
        trip_id: 'trip-1',
        readiness_state: 'planning_complete',
        status_label: 'Planning complete',
        summary: 'No booking items yet.',
        disclaimer: 'External bookings happen on provider sites.',
        total_items: 0,
        required_count: 0,
        booked_count: 0,
        pending_count: 0,
        skipped_count: 0,
        not_required_count: 0,
        needs_review_count: 0,
        completion_ratio: 0,
        outstanding_categories: [],
        categories: [],
      },
    };
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue(payload),
      })
    );

    const res = await listTripBookings('trip-1', null);
    expect(res.trip_id).toBe('trip-1');
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/trips/trip-1/bookings'),
      expect.objectContaining({ method: 'GET' })
    );
  });

  it('syncs, creates, updates, deletes bookings and fetches readiness', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          trip_id: 'trip-1',
          created_count: 2,
          updated_count: 0,
          preserved_booked_count: 0,
          needs_review_count: 0,
          bookings: [],
          readiness: { readiness_state: 'bookings_pending' },
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 201,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          id: 'b-1',
          trip_id: 'trip-1',
          category: 'experiences',
          title: 'Tea Ceremony',
          booking_status: 'pending',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          id: 'b-1',
          trip_id: 'trip-1',
          category: 'experiences',
          title: 'Tea Ceremony',
          booking_status: 'booked',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          id: 'b-1',
          trip_id: 'trip-1',
          deleted: true,
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          trip_id: 'trip-1',
          readiness_state: 'planning_complete',
        }),
      });
    vi.stubGlobal('fetch', fetchMock);

    const syncRes = await syncTripBookings('trip-1', null);
    expect(syncRes.created_count).toBe(2);
    expect(fetchMock.mock.calls[0]?.[0]).toContain('/trips/trip-1/bookings/sync');
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: 'POST' });

    const created = await createTripBooking('trip-1', null, {
      category: 'experiences',
      title: 'Tea Ceremony',
      external_booking_url: 'https://www.viator.com/kyoto-tea',
    });
    expect(created.id).toBe('b-1');
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({ method: 'POST' });

    const updated = await updateTripBooking('trip-1', null, 'b-1', {
      booking_status: 'booked',
    });
    expect(updated.booking_status).toBe('booked');
    expect(fetchMock.mock.calls[2]?.[0]).toContain('/trips/trip-1/bookings/b-1');
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({ method: 'PATCH' });

    const deleted = await deleteTripBooking('trip-1', null, 'b-1');
    expect(deleted.deleted).toBe(true);
    expect(fetchMock.mock.calls[3]?.[1]).toMatchObject({ method: 'DELETE' });

    const readiness = await getTripBookingReadiness('trip-1', null);
    expect(readiness.readiness_state).toBe('planning_complete');
    expect(fetchMock.mock.calls[4]?.[0]).toContain(
      '/trips/trip-1/booking-readiness'
    );
  });

  it('maps invalid_booking_url to a safe user-facing message', () => {
    const err = new TripApiError(
      'raw backend error',
      422,
      'invalid_booking_url'
    );
    expect(userFacingApiError(err)).toBe(
      'Booking URL must be a valid public http:// or https:// website address.'
    );
  });
});
