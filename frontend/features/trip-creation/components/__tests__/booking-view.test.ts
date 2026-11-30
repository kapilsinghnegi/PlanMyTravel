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

vi.mock('next-themes', () => ({
  useTheme: () => ({
    theme: 'light',
    resolvedTheme: 'light',
    setTheme: vi.fn(),
  }),
}));

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => ({ data: { user: { id: 'u1' } }, isPending: false }),
  },
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-1'),
  clearAuthTokenCache: vi.fn(),
}));

import { BookingView } from '../booking-view';
import { SharedTripView } from '../shared-trip-view';
import { TripSidebar } from '../trip-sidebar';
import type {
  ApiBookingReadiness,
  ApiSharedTripResponse,
  ApiTripBooking,
} from '../../types/api';

const sampleBookings: ApiTripBooking[] = [
  {
    id: 'bk-1',
    trip_id: 'trip-1',
    category: 'accommodation',
    title: 'Stay: Kyoto Machiya Boutique Hotel',
    description: '3 nights in Gion',
    booking_status: 'booked',
    is_manual: false,
    needs_review: true,
    review_reason: 'Selected accommodation option changed in trip plan.',
    travel_dates_label: '2026-10-10 to 2026-10-13',
    external_provider_name: 'Booking.com',
    external_booking_url: 'https://www.booking.com/hotel/jp/kyoto-machiya.html',
    alternative_links: [
      {
        label: 'Google Hotels',
        url: 'https://www.google.com/travel/hotels?q=Kyoto',
        provider: 'Google Hotels',
        link_type: 'search',
      },
    ],
    price_amount: 570,
    currency: 'USD',
    price_unit: 'total (3 nights, 1 room)',
    price_status: 'verified',
    price_source_name: 'booking.com',
    price_source_url: 'https://www.booking.com/hotel/jp/kyoto-machiya.html',
    price_retrieved_at: '2026-12-07T08:00:00Z',
    price_valid_until: null,
    price_assumptions: 'Includes estimated taxes.',
    booking_reference: 'PRIVATE-PNR-4455',
    user_notes: 'Ask for quiet courtyard room',
    source_activity_id: null,
    source_accommodation_id: 'hotel-1',
    created_at: '2026-12-07T08:00:00Z',
    updated_at: '2026-12-07T08:00:00Z',
  },
  {
    id: 'bk-2',
    trip_id: 'trip-1',
    category: 'intercity_transport',
    title: 'Tokyo -> Kyoto (JR Tokaido Shinkansen)',
    description: 'High-speed rail route',
    booking_status: 'pending',
    is_manual: false,
    needs_review: false,
    review_reason: null,
    travel_dates_label: '2026-10-10 to 2026-10-13',
    external_provider_name: 'JR SmartEX',
    external_booking_url: 'https://smart-ex.jp/en/',
    alternative_links: [],
    price_amount: 135,
    currency: 'USD',
    price_unit: 'per person',
    price_status: 'estimated',
    price_source_name: 'smart-ex.jp',
    price_source_url: 'https://smart-ex.jp/en/',
    price_retrieved_at: '2026-12-07T08:00:00Z',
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

const sampleReadiness: ApiBookingReadiness = {
  trip_id: 'trip-1',
  readiness_state: 'partially_booked',
  status_label: 'Partially booked',
  summary: '1 of 2 required booking(s) marked booked; 1 still pending.',
  disclaimer:
    'External link — confirm live pricing, availability, and terms directly on the provider site.',
  total_items: 2,
  required_count: 2,
  booked_count: 1,
  pending_count: 1,
  skipped_count: 0,
  not_required_count: 0,
  needs_review_count: 1,
  completion_ratio: 0.5,
  outstanding_categories: ['accommodation', 'intercity_transport'],
  categories: [
    {
      category: 'accommodation',
      total_items: 1,
      required_count: 1,
      booked_count: 1,
      pending_count: 0,
      skipped_count: 0,
      not_required_count: 0,
      needs_review_count: 1,
    },
    {
      category: 'intercity_transport',
      total_items: 1,
      required_count: 1,
      booked_count: 0,
      pending_count: 1,
      skipped_count: 0,
      not_required_count: 0,
      needs_review_count: 0,
    },
  ],
};

describe('BookingView, SharedTripView bookings, and sidebar navigation', () => {
  it('renders BookingView with readiness, external links, price freshness, review badge, and owner notes', () => {
    const html = renderToStaticMarkup(
      React.createElement(BookingView, {
        tripId: 'trip-1',
        guestSessionId: null,
        isAuthenticated: true,
        loading: false,
        initialData: {
          bookings: sampleBookings,
          readiness: sampleReadiness,
        },
      })
    );

    expect(html).toContain('Booking Readiness');
    expect(html).toContain('Partially booked');
    expect(html).toContain('Stay: Kyoto Machiya Boutique Hotel');
    expect(html).toContain('Needs review');
    expect(html).toContain('Verified price');
    expect(html).toContain('Estimated price');
    expect(html).toContain('https://www.booking.com/hotel/jp/kyoto-machiya.html');
    expect(html).toContain('https://smart-ex.jp/en/');
    expect(html).toContain('PRIVATE-PNR-4455');
    expect(html).toContain('Ask for quiet courtyard room');
    expect(html).toContain('Sync from trip plan');
    expect(html).toContain('Add booking item');
  });

  it('renders empty BookingView state when no requirements exist yet', () => {
    const html = renderToStaticMarkup(
      React.createElement(BookingView, {
        tripId: 'trip-1',
        guestSessionId: null,
        isAuthenticated: true,
        loading: false,
        initialData: {
          bookings: [],
          readiness: {
            ...sampleReadiness,
            readiness_state: 'planning_complete',
            status_label: 'Planning complete',
            total_items: 0,
            required_count: 0,
            booked_count: 0,
            pending_count: 0,
            needs_review_count: 0,
            completion_ratio: 0,
            outstanding_categories: [],
            categories: [],
          },
        },
      })
    );

    expect(html).toContain('No booking requirements generated yet');
    expect(html).toContain('Generate from trip plan');
    expect(html).toContain('Add manual booking');
  });

  it('renders Bookings link in TripSidebar navigation', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: false,
        setCollapsed: vi.fn(),
        activeView: 'bookings',
        onSelectView: vi.fn(),
        currentTripId: 'trip-1',
        currentTripName: 'Kyoto Adventure',
        currentTripLifecycle: 'active',
        trips: [],
        onSelectTrip: vi.fn(),
        onCreateTrip: vi.fn(),
        onSignOut: vi.fn(),
      })
    );

    expect(html).toContain('Bookings');
    expect(html).toContain('/trips/trip-1/bookings');
  });

  it('renders read-only booking summary on SharedTripView without private notes or references', () => {
    const sharedPayload: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-12-07T09:00:00Z',
      expires_at: null,
      overview: {
        display_name: 'San Francisco to Kyoto',
        destination: 'Kyoto, Japan',
        departure_location: 'San Francisco',
        duration_days: 4,
        duration_nights: 3,
        travel_dates: null,
        travellers: 2,
        rooms: 1,
        travel_style: 'Balanced',
        accommodation_preference: 'Boutique',
        interests: ['Temples'],
        special_requirements: [],
        stated_budget: null,
      },
      research_overview: 'Temples and gardens.',
      highlights: ['Kinkaku-ji'],
      budget: null,
      accommodation: null,
      itinerary: null,
      booking_readiness: {
        readiness_state: 'partially_booked',
        status_label: 'Partially booked',
        summary: '1 of 2 required booking(s) marked booked; 1 still pending.',
        total_items: 2,
        required_count: 2,
        booked_count: 1,
        pending_count: 1,
        skipped_count: 0,
        not_required_count: 0,
        needs_review_count: 0,
        outstanding_categories: ['intercity_transport'],
      },
      bookings: [
        {
          category: 'accommodation',
          title: 'Stay: Kyoto Machiya Boutique Hotel',
          description: '3 nights in Gion',
          booking_status: 'booked',
          travel_dates_label: '2026-10-10 to 2026-10-13',
          external_provider_name: 'Booking.com',
          external_booking_url:
            'https://www.booking.com/hotel/jp/kyoto-machiya.html',
          alternative_links: [],
          price_amount: 570,
          currency: 'USD',
          price_unit: 'total',
          price_status: 'verified',
          price_source_name: 'booking.com',
          price_retrieved_at: '2026-12-07T08:00:00Z',
        },
      ],
      practical_info: null,
      research_notes: [],
      sources: [],
      last_researched_at: null,
      pricing_disclaimer: 'Prices are estimates.',
    };

    const html = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'share-token-1',
        initialData: sharedPayload,
      })
    );

    expect(html).toContain('Booking Readiness &amp; External Links');
    expect(html).toContain('Stay: Kyoto Machiya Boutique Hotel');
    expect(html).toContain('Booking.com');
    expect(html).toContain('PlanMyTravel does not process reservations');
    expect(html).not.toContain('PRIVATE-PNR-4455');
    expect(html).not.toContain('Mark booked');
    expect(html).not.toContain('Add booking item');
  });

  it('displays FX-converted display currency alongside original foreign currency on BookingView', () => {
    const fxBookings: ApiTripBooking[] = [
      {
        ...sampleBookings[0],
        price_amount: 20000,
        currency: 'JPY',
        converted_amount: 11200,
        display_currency: 'INR',
        fx_rate: 0.56,
        fx_rate_date: '2026-12-06',
        fx_provider: 'frankfurter',
        conversion_status: 'converted',
      },
    ];
    const html = renderToStaticMarkup(
      React.createElement(BookingView, {
        tripId: 'trip-fx',
        guestSessionId: 'guest-1',
        isAuthenticated: true,
        loading: false,
        initialData: {
          bookings: fxBookings,
          readiness: { ...sampleReadiness, trip_id: 'trip-fx' },
          fx_disclaimer:
            'Indicative FX conversions via reference exchange rates.',
        },
      })
    );
    expect(html).toContain('11,200');
    expect(html).toContain('20,000');
    expect(html).toContain('Indicative FX conversions via reference exchange rates.');
  });
});
