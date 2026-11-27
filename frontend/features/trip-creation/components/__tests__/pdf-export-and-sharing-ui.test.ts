import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/link', () => ({
  default: ({
    href,
    children,
    ...rest
  }: {
    href: string;
    children?: React.ReactNode;
    [key: string]: unknown;
  }) => React.createElement('a', { href, ...rest }, children),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
  }),
}));

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => ({ data: { user: { id: 'u1' } }, isPending: false }),
  },
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-1'),
  clearAuthTokenCache: vi.fn(),
}));

vi.mock('@/components/ui/dialog', () => ({
  Dialog: ({
    open,
    children,
  }: {
    open?: boolean;
    children?: React.ReactNode;
  }) => (open ? React.createElement('div', { 'data-dialog': 'open' }, children) : null),
  DialogContent: ({ children }: { children?: React.ReactNode }) =>
    React.createElement('div', null, children),
  DialogHeader: ({ children }: { children?: React.ReactNode }) =>
    React.createElement('div', null, children),
  DialogTitle: ({ children }: { children?: React.ReactNode }) =>
    React.createElement('h2', null, children),
  DialogDescription: ({ children }: { children?: React.ReactNode }) =>
    React.createElement('p', null, children),
  DialogFooter: () => null,
}));

import { ItineraryView } from '../itinerary-view';
import { SharedTripView } from '../shared-trip-view';
import { TripShareDialog } from '../trip-share-dialog';
import type { ApiSharedTripResponse } from '../../types/api';
import type { Itinerary } from '../../types/itinerary';

describe('Trip sharing and PDF UI components', () => {
  it('shows sign-in requirement in TripShareDialog for guest users', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripShareDialog, {
        open: true,
        onOpenChange: vi.fn(),
        tripId: 'trip-1',
        tripName: 'Kyoto Adventure',
        isAuthenticated: false,
      })
    );
    expect(html).toContain('Sign in required to share trips');
    expect(html).toContain('Sign in to share');
    expect(html).not.toContain('Create read-only share link');
  });

  it('renders Share creation controls for authenticated users', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripShareDialog, {
        open: true,
        onOpenChange: vi.fn(),
        tripId: 'trip-1',
        tripName: 'Kyoto Adventure',
        isAuthenticated: true,
      })
    );
    expect(html).toContain('Share Trip (Read-Only)');
    expect(html).toContain('Create read-only share link');
    expect(html).toContain('Never expires');
    expect(html).toContain('7 days');
  });

  it('renders SharedTripView loading shell without any editing or chat controls', () => {
    const html = renderToStaticMarkup(
      React.createElement(SharedTripView, { token: 'sample-token-123' })
    );
    expect(html).toContain('Shared read-only trip plan');
    expect(html).toContain('Read-only');
    expect(html).toContain('Plan your own trip');
    expect(html).not.toContain('Save Checkpoint');
    expect(html).not.toContain('Generate Itinerary');
    expect(html).not.toContain('Finalize');
    expect(html).not.toContain('Assistant');
  });

  it('renders populated read-only SharedTripView with budget, itinerary, accommodation, and zero editing controls', () => {
    const payload: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-12-05T10:00:00Z',
      expires_at: '2026-12-12T10:00:00Z',
      overview: {
        display_name: 'München to Zürich',
        destination: 'Zürich',
        departure_location: 'München',
        duration_days: 2,
        duration_nights: 1,
        travel_dates: {
          precision: 'exact',
          start_date: '2026-09-10',
          end_date: '2026-09-11',
          month: null,
          year: null,
          description: null,
        },
        travellers: 2,
        rooms: 1,
        travel_style: 'Balanced',
        accommodation_preference: 'Boutique hotel',
        interests: ['Museums'],
        special_requirements: [],
        stated_budget: { amount: 2500, currency: 'EUR', basis: 'total' },
      },
      research_overview: 'Lakeside culture and alpine views.',
      highlights: ['Old Town'],
      budget: null,
      accommodation: {
        overview: 'Central stays.',
        recommended_tier: 'midrange',
        tier_recommendation_reason: 'Matches budget.',
        tiers: [],
        hotels: [
          {
            name: 'Hôtel Château Zürich',
            area: 'Old Town',
            address: 'Limmatquai 42',
            accommodation_type: 'Hotel',
            description: null,
            room_info: null,
            price_per_night: 220,
            currency: 'EUR',
            price_range_min: null,
            price_range_max: null,
            total_stay_price: 440,
            total_stay_price_min: null,
            total_stay_price_max: null,
            nights: 2,
            price_status: 'verified_offer',
            price_note: null,
            taxes_note: null,
            tier: 'midrange',
            budget_fit: 'within_budget',
            budget_fit_note: null,
            rating: 4.7,
            review_count: 120,
            provider: 'Booking.com',
            listing_url: 'https://booking.example.com/chateau',
            booking_links: [],
            confidence_status: 'verified',
            is_selected: true,
          },
        ],
      },
      itinerary: {
        version_number: 2,
        status: 'finalized',
        title: 'Zürich Finalized Plan',
        description: 'Two relaxing days',
        total_cost: 1450,
        currency: 'EUR',
        finalized_at: '2026-12-05T09:00:00Z',
        days: [
          {
            day_number: 1,
            date: '2026-09-10',
            title: 'Altstadt Walk',
            description: 'Explore historic center.',
            notes: 'Bring walking shoes.',
            theme: 'Culture',
            geographic_zone: 'Altstadt',
            activities: [
              {
                order_index: 0,
                title: 'Kunsthaus Zürich',
                description: 'Swiss art collection',
                activity_type: 'attraction',
                start_time: '10:00',
                end_time: '12:00',
                duration_minutes: 120,
                location_name: 'Heimplatz',
                location_address: 'Heimplatz 1',
                cost_amount: 30,
                currency: 'EUR',
              },
            ],
          },
        ],
        budget_analysis: {
          total_estimated_cost: 1450,
          per_person_estimate: 725,
          budget_limit: 2500,
          currency: 'EUR',
          completeness_status: 'partial',
          is_within_budget: true,
          deviation_amount: 0,
          remaining_budget: 1050,
          nights: 1,
          rooms: 1,
          travellers: 2,
          assumptions: ['Double occupancy'],
          missing_categories: ['Transfers'],
          explanation: 'Within target budget.',
          suggestions: [],
          breakdown: [
            {
              category: 'Accommodation',
              amount: 440,
              amount_min: null,
              amount_max: null,
              currency: 'EUR',
              scope: 'fixed_total',
              pricing_basis: 'fixed_total',
              price_source: 'verified_source',
              confidence_status: 'verified',
              calculation_label: null,
              assumption_note: null,
              is_missing: false,
              note: null,
            },
          ],
        },
        warnings: [],
      },
      practical_info: {
        visa: 'Schengen rules apply.',
        safety: 'Very safe.',
        health: null,
        money: null,
        connectivity: null,
        local_customs: null,
        best_time_to_visit: null,
        packing: null,
      },
      research_notes: [],
      sources: [
        {
          title: 'Zürich Tourism',
          url: 'https://www.zuerich.com/en',
          domain: 'zuerich.com',
          verification: 'verified',
        },
      ],
      last_researched_at: null,
      pricing_disclaimer: 'Prices are research estimates.',
    };

    const html = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'valid-token',
        initialData: payload,
      })
    );
    expect(html).toContain('Zürich Finalized Plan');
    expect(html).toContain('Hôtel Château Zürich');
    expect(html).toContain('Kunsthaus Zürich');
    expect(html).toContain('Unpriced budget categories');
    expect(html).toContain('Prices are research estimates.');
    expect(html).not.toContain('Save Checkpoint');
    expect(html).not.toContain('>Finalize<');
    expect(html).not.toContain('Reopen Draft');
    expect(html).not.toContain('Regenerate');
    expect(html).not.toContain('Delete');
    expect(html).not.toContain('<textarea');
  });

  it('renders PDF export button in ItineraryView and omits JSON export option', () => {
    const sampleItinerary: Itinerary = {
      id: 'itin-3',
      tripId: 'trip-1',
      versionNumber: 3,
      isActive: true,
      isHead: true,
      isCurrentlyFinalized: false,
      wasEverFinalized: false,
      status: 'draft',
      title: 'Kyoto Highlights',
      description: 'Three cultural days in Kyoto',
      totalCost: 900,
      currency: 'USD',
      versionSummary: null,
      sourceType: 'initial_generation',
      sourceVersionId: null,
      parentVersionNumber: null,
      changeStats: {},
      finalizedAt: null,
      reopenedAt: null,
      daysCount: 1,
      activitiesCount: 1,
      days: [
        {
          id: 'day-1',
          itineraryId: 'itin-3',
          dayNumber: 1,
          date: '2026-10-01',
          title: 'Higashiyama',
          description: null,
          notes: null,
          activityCount: 1,
          activities: [
            {
              id: 'act-1',
              dayId: 'day-1',
              orderIndex: 0,
              title: 'Kiyomizu-dera',
              description: null,
              activityType: 'attraction',
              startTime: '09:00',
              endTime: '11:00',
              durationMinutes: 120,
              locationName: 'Higashiyama',
              locationAddress: null,
              latitude: null,
              longitude: null,
              costAmount: 10,
              currency: 'USD',
              sourceEvidenceIds: [],
              isCustom: false,
              isManuallyEdited: false,
              manuallyEditedFields: [],
              isMustVisit: true,
              metadata: {},
              createdAt: '2026-12-05T10:00:00Z',
              updatedAt: '2026-12-05T10:00:00Z',
            },
          ],
          createdAt: '2026-12-05T10:00:00Z',
          updatedAt: '2026-12-05T10:00:00Z',
        },
      ],
      generationMetadata: {},
      createdAt: '2026-12-05T10:00:00Z',
      updatedAt: '2026-12-05T10:00:00Z',
    };

    const html = renderToStaticMarkup(
      React.createElement(ItineraryView, {
        tripId: 'trip-1',
        guestSessionId: null,
        isAuthenticated: true,
        research: { job: null, result: null },
        initialItinerary: sampleItinerary,
        onGoToChat: vi.fn(),
      })
    );

    expect(html).toContain('PDF v3');
    expect(html).not.toContain('Export v3');
    expect(html).not.toContain('.json');
  });
});
