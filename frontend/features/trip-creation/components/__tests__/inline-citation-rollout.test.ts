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

import {
  buildSourceContext,
  EntityCitations,
  InlineCitation,
  resolveCitationEntries,
  sanitizeCitationUrl,
} from '../inline-citation';
import { ChatMessage } from '../chat-message';
import { ResearchResults } from '../research-results';
import { SharedTripView } from '../shared-trip-view';
import { apiMessagesToChatMessages } from '../../services/trip-mapping';
import type { ApiMessage, ApiSharedTripResponse } from '../../types/api';
import type { ResearchResult, ResearchSource } from '../../types';

const OFFICIAL_SOURCE: ResearchSource = {
  id: 's11223344',
  title: 'Japan National Tourism Organization — Kyoto Guide',
  url: 'https://www.japan.travel/en/destinations/kansai/kyoto/',
  publisher: 'JNTO',
  domain: 'japan.travel',
  sourceType: 'official_tourism',
  category: 'tourism',
  trustLevel: 'high',
  confidence: 0.96,
  verification: 'verified',
  retrievedAt: '2026-12-07T10:00:00Z',
  publishedAt: '2026-11-01',
  section: 'attractions',
  citationNumber: 1,
};

const BOOKING_SOURCE: ResearchSource = {
  id: 's55667788',
  title: 'Kyoto Boutique Ryokan Listing',
  url: 'https://www.booking.com/hotel/jp/kyoto-boutique.html',
  publisher: 'Booking.com',
  domain: 'booking.com',
  sourceType: 'booking_platform',
  category: 'accommodation',
  trustLevel: 'medium',
  confidence: 0.88,
  verification: 'verified',
  retrievedAt: '2026-12-07T10:05:00Z',
  publishedAt: null,
  section: 'accommodation',
  citationNumber: 2,
};

describe('InlineCitation foundation & safety', () => {
  it('sanitizes URLs to allow http/https only and reject credentials or javascript schemes', () => {
    expect(sanitizeCitationUrl('https://www.japan.travel/en/')).toBe(
      'https://www.japan.travel/en/'
    );
    expect(sanitizeCitationUrl('http://example.org/info')).toBe(
      'http://example.org/info'
    );
    expect(sanitizeCitationUrl('javascript:alert(1)')).toBeNull();
    expect(sanitizeCitationUrl('data:text/html,hi')).toBeNull();
    expect(
      sanitizeCitationUrl('https://user:secret@example.com/private')
    ).toBeNull();
    expect(sanitizeCitationUrl('   ')).toBeNull();
  });

  it('builds source context, resolves citations cleanly, and ignores dangling source IDs', () => {
    const ctx = buildSourceContext([OFFICIAL_SOURCE, BOOKING_SOURCE]);
    expect(ctx.sourceMap.size).toBe(2);
    expect(ctx.citationNumberById.get('s11223344')).toBe(1);
    expect(ctx.citationNumberById.get('s55667788')).toBe(2);

    const resolved = resolveCitationEntries({
      evidenceRefs: [
        {
          claimType: 'opening_hours',
          claimKey: 'kinkakuji',
          claimText: 'Open 9:00-17:00',
          sourceId: 's11223344',
          excerpt: 'Open daily 9:00 to 17:00',
          status: 'verified',
          trustLevel: 'high',
          citationNumber: 1,
        },
        {
          claimType: 'fact',
          claimKey: 'dangling',
          sourceId: 'nonexistent-source',
          status: 'unverified',
          trustLevel: 'unverified',
        },
      ],
      sourceMap: ctx.sourceMap,
      citationNumberById: ctx.citationNumberById,
      sourceByNumber: ctx.sourceByNumber,
    });

    expect(resolved).toHaveLength(1);
    expect(resolved[0]?.citationNumber).toBe(1);
    expect(resolved[0]?.source?.publisher).toBe('JNTO');
    expect(resolved[0]?.safeUrl).toBe(
      'https://www.japan.travel/en/destinations/kansai/kyoto/'
    );

    const fallbackByNum = resolveCitationEntries({
      citationNumbers: [2],
      sourceMap: ctx.sourceMap,
      sourceByNumber: ctx.sourceByNumber,
    });
    expect(fallbackByNum).toHaveLength(1);
    expect(fallbackByNum[0]?.source?.id).toBe('s55667788');
  });

  it('renders InlineCitation trigger button and honest unsourced badge only when enabled', () => {
    const htmlWithCitation = renderToStaticMarkup(
      React.createElement(InlineCitation, {
        sources: [OFFICIAL_SOURCE],
        evidenceRefs: [
          {
            claimType: 'fact',
            claimKey: 'fushimi',
            sourceId: 's11223344',
            status: 'verified',
            trustLevel: 'high',
            citationNumber: 1,
          },
        ],
      })
    );
    expect(htmlWithCitation).toContain('[1]');
    expect(htmlWithCitation).toContain(
      'aria-label="View citation [1]: Japan National Tourism Organization — Kyoto Guide"'
    );

    const ctx = buildSourceContext([OFFICIAL_SOURCE]);
    const htmlUnsourcedHidden = renderToStaticMarkup(
      React.createElement(EntityCitations, {
        sourceMap: ctx.sourceMap,
        citationNumberById: ctx.citationNumberById,
        sourceIds: ['unknown-id'],
        showUnsourcedBadge: false,
      })
    );
    expect(htmlUnsourcedHidden).toBe('');

    const htmlUnsourcedShown = renderToStaticMarkup(
      React.createElement(EntityCitations, {
        sourceMap: ctx.sourceMap,
        citationNumberById: ctx.citationNumberById,
        sourceIds: [],
        showUnsourcedBadge: true,
        unsourcedLabel: 'User-added',
      })
    );
    expect(htmlUnsourcedShown).toContain('User-added');
  });
});

describe('Assistant & Cross-Surface Citation Rollout', () => {
  it('maps API message sources and evidence_refs and renders inline citation triggers in ChatMessage', () => {
    const apiMsg: ApiMessage = {
      id: 'm1',
      role: 'assistant',
      content:
        'Visit Fushimi Inari early [1], and stay in Gion [s55667788]. Ignore bad [99].',
      sources: [
        {
          id: 's11223344',
          title: OFFICIAL_SOURCE.title,
          url: OFFICIAL_SOURCE.url,
          publisher: 'JNTO',
          domain: 'japan.travel',
          source_type: 'official_tourism',
          category: 'tourism',
          trust_level: 'high',
          confidence: 0.96,
          verification: 'verified',
          retrieved_at: '2026-12-07T10:00:00Z',
          section: 'attractions',
          citation_number: 1,
        },
        {
          id: 's55667788',
          title: BOOKING_SOURCE.title,
          url: BOOKING_SOURCE.url,
          publisher: 'Booking.com',
          domain: 'booking.com',
          source_type: 'booking_platform',
          category: 'accommodation',
          trust_level: 'medium',
          confidence: 0.88,
          verification: 'verified',
          retrieved_at: '2026-12-07T10:05:00Z',
          section: 'accommodation',
          citation_number: 2,
        },
      ],
      evidence_refs: [
        {
          claim_type: 'recommendation',
          claim_key: 'msg_1',
          source_id: 's11223344',
          status: 'verified',
          trust_level: 'high',
          citation_number: 1,
        },
      ],
      created_at: '2026-12-07T10:10:00Z',
    };

    const [mapped] = apiMessagesToChatMessages([apiMsg]);
    expect(mapped.sources).toHaveLength(2);
    expect(mapped.evidenceRefs).toHaveLength(1);

    const html = renderToStaticMarkup(
      React.createElement(ChatMessage, { message: mapped })
    );
    expect(html).toContain('[1]');
    expect(html).toContain('[2]');
    expect(html).toContain(
      'aria-label="View citation [1]: Japan National Tourism Organization — Kyoto Guide"'
    );
    expect(html).toContain(
      'aria-label="View citation [2]: Kyoto Boutique Ryokan Listing"'
    );
    expect(html).not.toContain('aria-label="View citation [99]');
  });

  it('renders InlineCitation triggers across ResearchResults entities', () => {
    const result: ResearchResult = {
      destination: 'Kyoto',
      overview: 'Cultural capital of Japan.',
      highlights: ['Temples'],
      insights: [],
      attractions: [
        {
          id: 'att-1',
          name: 'Fushimi Inari Taisha',
          category: 'shrine',
          description: 'Famous torii gate shrine.',
          location: 'Fushimi',
          estimatedDuration: '2 hours',
          bestTime: 'Morning',
          priceNote: 'Free entry',
          sourceIds: ['s11223344'],
          evidenceRefs: [
            {
              claimType: 'fact',
              claimKey: 'att-1',
              sourceId: 's11223344',
              status: 'verified',
              trustLevel: 'high',
              citationNumber: 1,
            },
          ],
          confidenceStatus: 'verified',
          bookingLinks: [],
        },
      ],
      localExperiences: [],
      restaurants: [
        {
          id: 'rest-1',
          name: 'Nishiki Warai',
          cuisine: 'Japanese',
          area: 'Nakagyo',
          geographicZone: 'Central Kyoto',
          description: 'Casual okonomiyaki near Nishiki Market.',
          priceNote: 'JPY 1500',
          mealTypes: ['lunch', 'dinner'],
          rating: 4.4,
          reviewCount: 310,
          sourceIds: ['s11223344'],
          image: null,
          confidenceStatus: 'estimated',
          bookingLinks: [],
        },
      ],
      dayTrips: [],
      transportation: {
        overview: 'Frequent trains from Tokyo.',
        options: [],
        routes: [
          {
            id: 'rt-1',
            mode: 'train',
            operator: 'JR Central',
            departureLocation: 'Tokyo',
            arrivalLocation: 'Kyoto',
            durationNote: '2h 15m',
            priceNote: 'JPY 14170',
            priceAmount: 14170,
            priceCurrency: 'JPY',
            priceScope: 'per_person',
            priceStatus: 'sourced_indicative',
            listingUrl: null,
            bookingLinks: [],
            sourceIds: ['s11223344'],
            confidenceStatus: 'verified',
          },
        ],
        transfers: [
          {
            id: 'tr-1',
            name: 'Haruka Express (KIX to Kyoto)',
            description: 'Direct airport rail link.',
            durationNote: '75 mins',
            priceNote: 'JPY 2200',
            priceStatus: 'sourced_indicative',
            sourceIds: ['s11223344'],
            bookingLinks: [],
          },
        ],
      },
      accommodation: {
        overview: 'Stay near Gion or Kyoto Station.',
        areas: [],
        hotels: [
          {
            id: 'ht-1',
            name: 'Kyoto Machiya Inn',
            area: 'Gion',
            address: null,
            accommodationType: 'Ryokan',
            description: 'Traditional inn.',
            pricePerNight: 180,
            currency: 'USD',
            priceScope: 'per_room_per_night',
            priceNote: '$180/night',
            rating: 4.7,
            reviewCount: 120,
            provider: 'Booking.com',
            listingUrl: null,
            tier: 'midrange',
            priceStatus: 'sourced_indicative',
            taxesNote: null,
            image: null,
            lastCheckedAt: null,
            matchesBudget: true,
            confidenceStatus: 'verified',
            bookingLinks: [],
            sourceIds: ['s55667788'],
          },
        ],
      },
      practicalInfo: {
        visa: 'Check official entry requirements.',
        safety: null,
        health: null,
        money: null,
        connectivity: null,
        localCustoms: null,
        bestTimeToVisit: null,
        packing: null,
        sourceIds: ['s11223344'],
      },
      budget: {
        currency: 'USD',
        totalEstimate: 1200,
        perPersonEstimate: 600,
        statedBudget: null,
        withinBudget: null,
        completenessStatus: 'partial',
        breakdown: [
          {
            category: 'Accommodation',
            amount: 540,
            scope: 'per_room_per_booking',
            note: '3 nights estimate',
            sourceIds: ['s55667788'],
          },
        ],
        notes: [],
      },
      sources: [OFFICIAL_SOURCE, BOOKING_SOURCE],
      schemaVersion: '5.11.5',
      synthesisStatus: 'complete',
      researchNotes: [],
      pricingDisclaimer: 'Verify live prices before booking.',
    };

    const html = renderToStaticMarkup(
      React.createElement(ResearchResults, { result })
    );
    expect(html).toContain('Fushimi Inari Taisha');
    expect(html).toContain('Kyoto Machiya Inn');
    expect(html).toContain(
      'aria-label="View citation [1]: Japan National Tourism Organization — Kyoto Guide"'
    );
    expect(html).toContain(
      'aria-label="View citation [2]: Kyoto Boutique Ryokan Listing"'
    );
  });

  it('renders citation triggers and numbered bibliography on SharedTripView', () => {
    const shared: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-12-07T12:00:00Z',
      expires_at: null,
      overview: {
        display_name: 'Kyoto Cultural Escape',
        destination: 'Kyoto, Japan',
        departure_location: null,
        duration_days: 3,
        duration_nights: 2,
        travel_dates: null,
        travellers: 2,
        rooms: 1,
        travel_style: null,
        accommodation_preference: null,
        destination_scope_mode: 'auto',
        confirmed_destinations: ['Kyoto'],
        interests: ['temples'],
        special_requirements: [],
        stated_budget: null,
      },
      research_overview: 'Autumn highlights across Kyoto.',
      highlights: ['Temples'],
      budget: {
        currency: 'USD',
        total_estimate: 900,
        per_person_estimate: 450,
        stated_budget: null,
        within_budget: null,
        remaining_budget: null,
        shortfall_amount: null,
        accommodation_estimate: 540,
        accommodation_estimate_min: null,
        accommodation_estimate_max: null,
        budget_fit_explanation: null,
        nights: 2,
        rooms: 1,
        travellers: 2,
        completeness_status: 'partial',
        missing_categories: [],
        unpriced_categories: [],
        budget_fit: 'incomplete_estimate',
        adjustment_suggestions: [],
        assumptions: [],
        breakdown: [
          {
            category: 'Accommodation',
            amount: 540,
            amount_min: 540,
            amount_max: 540,
            currency: 'USD',
            scope: 'per_room_per_booking',
            pricing_basis: 'total_stay',
            price_source: 'hotel_option',
            confidence_status: 'verified',
            calculation_label: '3 nights',
            assumption_note: null,
            is_missing: false,
            note: null,
            citation_numbers: [2],
          },
        ],
        notes: [],
      },
      accommodation: {
        overview: 'Gion & Station areas.',
        recommended_tier: 'midrange',
        tier_recommendation_reason: null,
        tiers: [],
        hotels: [
          {
            name: 'Kyoto Machiya Inn',
            area: 'Gion',
            address: null,
            accommodation_type: 'Ryokan',
            description: 'Central stay',
            room_info: null,
            price_per_night: 180,
            currency: 'USD',
            price_range_min: 180,
            price_range_max: 180,
            total_stay_price: 540,
            total_stay_price_min: 540,
            total_stay_price_max: 540,
            nights: 3,
            price_status: 'sourced_indicative',
            price_note: null,
            taxes_note: null,
            tier: 'midrange',
            budget_fit: null,
            budget_fit_note: null,
            rating: 4.7,
            review_count: 120,
            provider: 'Booking.com',
            listing_url: 'https://www.booking.com/hotel/jp/kyoto-boutique.html',
            booking_links: [],
            confidence_status: 'verified',
            is_selected: true,
            citation_numbers: [2],
          },
        ],
      },
      itinerary: {
        version_number: 1,
        status: 'finalized',
        title: '3-Day Kyoto Itinerary',
        description: null,
        total_cost: 900,
        currency: 'USD',
        finalized_at: '2026-12-07T11:50:00Z',
        days: [
          {
            day_number: 1,
            date: '2026-10-10',
            title: 'Fushimi & Gion',
            description: null,
            notes: null,
            theme: null,
            geographic_zone: null,
            activities: [
              {
                order_index: 0,
                title: 'Fushimi Inari Taisha',
                description: 'Morning shrine walk',
                activity_type: 'attraction',
                start_time: '09:00',
                end_time: '11:00',
                duration_minutes: 120,
                location_name: 'Fushimi Ward',
                location_address: null,
                cost_amount: 0,
                currency: 'USD',
                citation_numbers: [1],
              },
            ],
          },
        ],
        budget_analysis: null,
        warnings: [],
      },
      bookings: [
        {
          category: 'accommodation',
          title: 'Stay: Kyoto Machiya Inn',
          description: '3 nights',
          booking_status: 'pending',
          travel_dates_label: '2026-10-10 to 2026-10-13',
          external_provider_name: 'Booking.com',
          external_booking_url:
            'https://www.booking.com/hotel/jp/kyoto-boutique.html',
          alternative_links: [],
          price_amount: 540,
          currency: 'USD',
          price_unit: 'per stay',
          price_status: 'sourced_indicative',
          price_source_name: 'Booking.com',
          price_retrieved_at: null,
          citation_numbers: [2],
        },
      ],
      practical_info: null,
      research_notes: [],
      sources: [
        {
          id: 's11223344',
          citation_number: 1,
          title: OFFICIAL_SOURCE.title,
          url: OFFICIAL_SOURCE.url,
          publisher: 'JNTO',
          domain: 'japan.travel',
          source_type: 'official_tourism',
          trust_level: 'high',
          verification: 'verified',
        },
        {
          id: 's55667788',
          citation_number: 2,
          title: BOOKING_SOURCE.title,
          url: BOOKING_SOURCE.url,
          publisher: 'Booking.com',
          domain: 'booking.com',
          source_type: 'booking_platform',
          trust_level: 'medium',
          verification: 'verified',
        },
      ],
      last_researched_at: '2026-12-07T10:15:00Z',
      pricing_disclaimer: 'Verify live rates before booking.',
    };

    const html = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'share-tok',
        initialData: shared,
      })
    );
    expect(html).toContain(
      'aria-label="View citation [1]: Japan National Tourism Organization — Kyoto Guide"'
    );
    expect(html).toContain(
      'aria-label="View citation [2]: Kyoto Boutique Ryokan Listing"'
    );
    expect(html).toContain('[1]');
    expect(html).toContain('[2]');
    expect(html).toContain('JNTO');
  });
});
