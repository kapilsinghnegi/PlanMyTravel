import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/client', () => ({
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-token-1'),
  clearAuthTokenCache: vi.fn(),
}));

import {
  createTripShareLink,
  downloadTripPdf,
  getSharedTrip,
  listTripShareLinks,
  revokeTripShareLink,
  TripApiError,
} from '../trip-api';

describe('PDF export and trip sharing API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('downloads PDF binary with authorization and Content-Disposition filename', async () => {
    const pdfBlob = new Blob(['%PDF-1.4\n%test'], { type: 'application/pdf' });
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        headers: new Headers({
          'content-disposition':
            'attachment; filename="planmytravel-zurich-v2.pdf"',
        }),
        blob: vi.fn().mockResolvedValue(pdfBlob),
      })
    );

    const result = await downloadTripPdf('trip-1', { itineraryId: 'itin-2' });
    expect(result.filename).toBe('planmytravel-zurich-v2.pdf');
    expect(result.blob).toBe(pdfBlob);
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/trips/trip-1/export/pdf?itinerary_id=itin-2'),
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({
          Accept: 'application/pdf',
          Authorization: 'Bearer jwt-token-1',
        }),
      })
    );
  });

  it('throws TripApiError when PDF download fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 404,
        json: vi.fn().mockResolvedValue({
          detail: 'Trip not found',
          code: 'trip_not_found',
        }),
      })
    );

    await expect(downloadTripPdf('missing-trip')).rejects.toMatchObject({
      name: 'TripApiError',
      status: 404,
      code: 'trip_not_found',
    });
  });

  it('creates, lists, and revokes share links with authenticated user auth', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 201,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          id: 'share-1',
          trip_id: 'trip-1',
          label: 'Family',
          status: 'active',
          created_at: '2026-12-05T10:00:00Z',
          expires_at: null,
          revoked_at: null,
          last_accessed_at: null,
          access_count: 0,
          share_token: 'secret-token-xyz',
          share_url: 'http://localhost:3000/shared/secret-token-xyz',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          links: [
            {
              id: 'share-1',
              trip_id: 'trip-1',
              label: 'Family',
              status: 'active',
              created_at: '2026-12-05T10:00:00Z',
              expires_at: null,
              revoked_at: null,
              last_accessed_at: null,
              access_count: 2,
            },
          ],
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: vi.fn().mockResolvedValue({
          id: 'share-1',
          trip_id: 'trip-1',
          label: 'Family',
          status: 'revoked',
          created_at: '2026-12-05T10:00:00Z',
          expires_at: null,
          revoked_at: '2026-12-05T11:00:00Z',
          last_accessed_at: null,
          access_count: 2,
        }),
      });
    vi.stubGlobal('fetch', fetchMock);

    const created = await createTripShareLink('trip-1', { label: 'Family' });
    expect(created.share_token).toBe('secret-token-xyz');

    const listed = await listTripShareLinks('trip-1');
    expect(listed.links).toHaveLength(1);

    const revoked = await revokeTripShareLink('trip-1', 'share-1');
    expect(revoked.status).toBe('revoked');
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      expect.stringContaining('/trips/trip-1/shares/share-1'),
      expect.objectContaining({ method: 'DELETE' })
    );
  });

  it('fetches public shared trip without sending Authorization or cookies', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({
          is_read_only: true,
          shared_at: '2026-12-05T10:00:00Z',
          expires_at: null,
          overview: {
            display_name: 'Tokyo Trip',
            destination: 'Tokyo',
            departure_location: null,
            duration_days: 3,
            duration_nights: 2,
            travel_dates: null,
            travellers: 2,
            rooms: 1,
            travel_style: null,
            accommodation_preference: null,
            interests: [],
            special_requirements: [],
            stated_budget: null,
          },
          research_overview: null,
          highlights: [],
          budget: null,
          accommodation: null,
          itinerary: null,
          practical_info: null,
          research_notes: [],
          sources: [],
          last_researched_at: null,
          pricing_disclaimer: 'Estimates only.',
        }),
      })
    );

    const shared = await getSharedTrip('tok-123');
    expect(shared.is_read_only).toBe(true);
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/shared-trips/tok-123'),
      expect.objectContaining({
        method: 'GET',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      })
    );
    const callOptions = vi.mocked(global.fetch).mock.calls[0]?.[1];
    expect(callOptions?.credentials).toBeUndefined();
  });

  it('surfaces error for invalid or expired share links', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 404,
        json: vi.fn().mockResolvedValue({
          detail: 'This shared trip link is invalid, expired, or has been revoked.',
          code: 'share_link_unavailable',
        }),
      })
    );

    await expect(getSharedTrip('bad-token')).rejects.toBeInstanceOf(TripApiError);
  });
});
