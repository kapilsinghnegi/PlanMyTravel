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

import { ExternalLinksBar } from '../entity-image';
import { BookingView } from '../booking-view';
import type { ApiBookingReadiness, ApiTripBooking } from '../../types/api';

describe('Task 5.11.4 Booking & Link Hygiene UI', () => {
  it('filters informational/unsafe links from ExternalLinksBar and distinguishes info links', () => {
    const html = renderToStaticMarkup(
      React.createElement(ExternalLinksBar, {
        links: [
          {
            label: 'Official Ticket Portal',
            url: 'https://tickets.example.com/book',
            provider: 'Tickets',
            linkType: 'direct_booking',
          },
          {
            label: 'Travel Blog Post',
            url: 'https://example.com/blog/kyoto',
            provider: 'Blog',
            linkType: 'informational',
          },
          {
            label: 'Unsafe Link',
            url: 'javascript:alert(1)',
            provider: 'XSS',
            linkType: 'direct_booking',
          },
        ],
        informationalLinks: [
          {
            label: 'Reference on wikipedia.org',
            url: 'https://en.wikipedia.org/wiki/Kyoto',
            provider: 'wikipedia.org',
            linkType: 'informational',
          },
        ],
      })
    );

    expect(html).toContain('Official Ticket Portal');
    expect(html).toContain('(Book)');
    expect(html).not.toContain('Travel Blog Post');
    expect(html).not.toContain('javascript:alert(1)');
    expect(html).toContain('Reference on wikipedia.org (Info)');
  });

  it('renders unavailable link fallback cleanly when no booking links exist', () => {
    const html = renderToStaticMarkup(
      React.createElement(ExternalLinksBar, {
        links: [],
        showUnavailableNote: true,
      })
    );
    expect(html).toContain('Booking link unavailable');
  });

  it('distinguishes airport transfers and rail journeys in BookingView', () => {
    const bookings: ApiTripBooking[] = [
      {
        id: 'bk-air',
        trip_id: 'trip-1',
        category: 'airport_transfers',
        title: 'Narita Express Airport Transfer',
        description: 'Airport rail transfer to Shinjuku',
        booking_status: 'pending',
        is_manual: false,
        needs_review: false,
        review_reason: null,
        travel_dates_label: 'Day 1',
        external_provider_name: null,
        external_booking_url: null,
        primary_link_type: 'unavailable',
        alternative_links: [],
        price_amount: null,
        currency: null,
        price_unit: null,
        price_status: 'unavailable',
        price_source_name: null,
        price_source_url: null,
        price_retrieved_at: null,
        price_valid_until: null,
        price_assumptions: null,
        booking_reference: null,
        user_notes: null,
        source_activity_id: null,
        source_accommodation_id: null,
        created_at: '2026-12-07T08:00:00Z',
        updated_at: '2026-12-07T08:00:00Z',
      },
      {
        id: 'bk-rail',
        trip_id: 'trip-1',
        category: 'rail_journeys',
        title: 'Train: Tokyo to Kyoto',
        description: 'Shinkansen rail',
        booking_status: 'pending',
        is_manual: false,
        needs_review: false,
        review_reason: null,
        travel_dates_label: 'Day 3',
        external_provider_name: 'SmartEX',
        external_booking_url: 'https://smart-ex.jp/en/',
        primary_link_type: 'official_provider',
        alternative_links: [],
        price_amount: 14000,
        currency: 'JPY',
        price_unit: 'per person',
        price_status: 'estimated',
        price_source_name: null,
        price_source_url: null,
        price_retrieved_at: null,
        price_valid_until: null,
        price_assumptions: null,
        booking_reference: null,
        user_notes: null,
        source_activity_id: null,
        source_accommodation_id: null,
        created_at: '2026-12-07T08:00:00Z',
        updated_at: '2026-12-07T08:00:00Z',
      },
    ];
    const readiness: ApiBookingReadiness = {
      trip_id: 'trip-1',
      readiness_state: 'bookings_pending',
      status_label: 'Bookings pending',
      summary: '2 bookings pending',
      disclaimer:
        'External link — confirm live pricing, availability, and terms directly on the provider site.',
      total_items: 2,
      required_count: 2,
      booked_count: 0,
      pending_count: 2,
      skipped_count: 0,
      not_required_count: 0,
      needs_review_count: 0,
      completion_ratio: 0,
      outstanding_categories: ['airport_transfers', 'rail_journeys'],
      categories: [],
    };
    const html = renderToStaticMarkup(
      React.createElement(BookingView, {
        tripId: 'trip-1',
        guestSessionId: null,
        isAuthenticated: true,
        loading: false,
        initialData: {
          bookings,
          readiness,
        },
      })
    );

    expect(html).toContain('Airport transfers (1)');
    expect(html).toContain('Rail journeys (1)');
    expect(html).toContain('Official provider');
    expect(html).toContain('Booking link unavailable');
  });
});
