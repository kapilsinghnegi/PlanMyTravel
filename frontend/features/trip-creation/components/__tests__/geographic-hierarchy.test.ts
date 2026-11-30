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
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => ({ data: { user: { id: 'u1' } }, isPending: false }),
  },
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-1'),
  clearAuthTokenCache: vi.fn(),
}));

import { apiResearchToResult } from '@/features/trip-creation/services/research-mapping';
import { mapActivityResponse } from '@/features/trip-creation/services/itinerary-mapping';
import { ResearchResults } from '@/features/trip-creation/components/research-results';
import { ItineraryView } from '@/features/trip-creation/components/itinerary-view';
import { SharedTripView } from '@/features/trip-creation/components/shared-trip-view';
import type { ApiResearchContent, ApiSharedTripResponse } from '@/features/trip-creation/types/api';
import type { Itinerary } from '@/features/trip-creation/types/itinerary';

function makeApiResearch(): ApiResearchContent {
  return {
    destination: 'Japan',
    overview: 'Country-level research across Tokyo and Kyoto.',
    highlights: ['Tokyo', 'Kyoto'],
    insights: [],
    attractions: [
      {
        id: 'sensoji',
        name: 'Senso-ji Temple',
        category: 'Culture',
        description: 'Historic temple in Tokyo.',
        location: 'Asakusa, Tokyo',
        latitude: 35.7148,
        longitude: 139.7967,
        coordinate_source: 'research_evidence',
        coordinate_confidence: 'high',
        normalized_location: {
          name: 'Senso-ji Temple',
          normalized_name: 'Senso-ji Temple, Tokyo, Japan',
          location_type: 'venue',
          city: 'Tokyo',
          country_code: 'JP',
          country_name: 'Japan',
          latitude: 35.7148,
          longitude: 139.7967,
        },
        estimated_duration: '2 hours',
        price_note: 'Free',
        best_time: 'Morning',
        source_ids: [],
      },
      {
        id: 'null-island',
        name: 'Fushimi Inari',
        category: 'Culture',
        description: 'Shrine in Kyoto.',
        location: 'Kyoto',
        latitude: 0,
        longitude: 0,
        estimated_duration: '2 hours',
        price_note: 'Free',
        best_time: 'Morning',
        source_ids: [],
      },
    ],
    local_experiences: [
      {
        id: 'exp-1',
        name: 'Tsukiji Market',
        category: 'Food',
        description: 'Seafood walk.',
        location: 'Tsukiji, Tokyo',
        latitude: 35.6655,
        longitude: 139.7707,
        price_note: 'Free',
        best_for: 'Foodies',
        source_ids: [],
      },
    ],
    restaurants: [
      {
        id: 'rest-1',
        name: 'Kikunoi',
        area: 'Kyoto',
        latitude: 35.0005,
        longitude: 135.781,
        description: 'Kaiseki',
        source_ids: [],
      },
    ],
    day_trips: [
      {
        id: 'dt-1',
        name: 'Nikko',
        region: 'Tochigi',
        latitude: 36.758,
        longitude: 139.5987,
        description: 'Shrines',
        source_ids: [],
      },
    ],
    transportation: { overview: 'Rail network', options: [] },
    accommodation: {
      overview: 'Stay centrally.',
      areas: [],
      hotels: [
        {
          id: 'h1',
          name: 'Park Hotel Tokyo',
          area: 'Tokyo',
          latitude: 35.6626,
          longitude: 139.7596,
          source_ids: [],
        },
      ],
    },
    practical_info: {
      visa: null,
      safety: null,
      health: null,
      money: null,
      connectivity: null,
      local_customs: null,
      best_time_to_visit: null,
      packing: null,
      source_ids: [],
    },
    budget: {
      currency: 'USD',
      total_estimate: 1800,
      per_person_estimate: 900,
      breakdown: [],
      notes: [],
      stated_budget: null,
      within_budget: null,
    },
    sources: [],
    synthesis_status: 'complete',
    research_notes: [],
    destination_hierarchy: {
      name: 'Japan',
      normalized_name: 'Japan',
      location_type: 'country',
      country_code: 'JP',
      country_name: 'Japan',
    },
    confirmed_destinations: [],
    suggested_destinations: [
      {
        name: 'Tokyo',
        normalized_name: 'Tokyo, Japan',
        location_type: 'city',
        country_code: 'JP',
        country_name: 'Japan',
        city: 'Tokyo',
      },
      {
        name: 'Kyoto',
        normalized_name: 'Kyoto, Japan',
        location_type: 'city',
        country_code: 'JP',
        country_name: 'Japan',
        city: 'Kyoto',
      },
    ],
    requires_destination_specificity: true,
    specificity_message:
      'Choose one or more cities in Japan or generate a country-wide overview.',
    destination_scope_mode: 'auto',
    schema_version: '2.0',
    pricing_disclaimer: 'Estimated prices.',
  };
}

describe('Geographic hierarchy, specificity & coordinate preservation', () => {
  it('preserves valid coordinates and strips (0, 0) placeholders across research and itinerary mappers', () => {
    const mapped = apiResearchToResult(makeApiResearch());
    expect(mapped).not.toBeNull();
    expect(mapped?.destinationHierarchy?.locationType).toBe('country');
    expect(mapped?.requiresDestinationSpecificity).toBe(true);
    expect(mapped?.suggestedDestinations?.map((s) => s.name)).toEqual([
      'Tokyo',
      'Kyoto',
    ]);
    expect(mapped?.attractions[0].latitude).toBeCloseTo(35.7148);
    expect(mapped?.attractions[0].longitude).toBeCloseTo(139.7967);
    expect(mapped?.attractions[1].latitude).toBeNull();
    expect(mapped?.attractions[1].longitude).toBeNull();
    expect(mapped?.localExperiences[0].latitude).toBeCloseTo(35.6655);
    expect(mapped?.restaurants?.[0].latitude).toBeCloseTo(35.0005);
    expect(mapped?.dayTrips?.[0].latitude).toBeCloseTo(36.758);
    expect(mapped?.accommodation.hotels?.[0].latitude).toBeCloseTo(35.6626);

    const mappedAct = mapActivityResponse({
      id: 'act-1',
      day_id: 'day-1',
      order_index: 0,
      title: 'Test Stop',
      description: null,
      activity_type: 'attraction',
      start_time: '09:00',
      end_time: '10:00',
      duration_minutes: 60,
      location_name: 'Asakusa',
      location_address: null,
      latitude: 0,
      longitude: 0,
      cost_amount: 0,
      currency: 'USD',
      source_evidence_ids: [],
      is_custom: false,
      is_manually_edited: false,
      is_must_visit: false,
      metadata: {},
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    });
    expect(mappedAct.latitude).toBeNull();
    expect(mappedAct.longitude).toBeNull();
  });

  it('shows country hierarchy badge and read-only suggested destinations without auto-confirming', () => {
    const result = apiResearchToResult(makeApiResearch())!;
    const html = renderToStaticMarkup(
      React.createElement(ResearchResults, { result })
    );
    expect(html).toContain('Research for Japan');
    expect(html).toContain('country');
    expect(html).toContain('Suggested destinations (not auto-selected)');
    expect(html).toContain('Tokyo');
    expect(html).toContain('Kyoto');
    expect(html).not.toContain('Confirmed cities:');
  });

  it('prompts user to confirm suggested cities or choose country-wide itinerary before generation', () => {
    const result = apiResearchToResult(makeApiResearch())!;
    const html = renderToStaticMarkup(
      React.createElement(ItineraryView, {
        tripId: null,
        guestSessionId: null,
        research: { job: null, result },
        onGoToChat: vi.fn(),
      })
    );
    expect(html).toContain('Confirm destinations before building itinerary');
    expect(html).toContain('Confirm Cities &amp; Generate');
    expect(html).toContain('Generate Country-Wide Itinerary');
  });

  it('renders estimated route transit distance distinction in ItineraryView and SharedTripView', () => {
    const itinerary: Itinerary = {
      id: 'itin-1',
      tripId: 'trip-1',
      versionNumber: 1,
      isActive: true,
      isHead: true,
      isCurrentlyFinalized: false,
      wasEverFinalized: false,
      status: 'draft',
      title: 'Japan Explorer',
      description: 'Focused on Tokyo',
      totalCost: 20,
      currency: 'USD',
      versionSummary: null,
      sourceType: 'initial_generation',
      sourceVersionId: null,
      parentVersionNumber: null,
      changeStats: {},
      finalizedAt: null,
      reopenedAt: null,
      daysCount: 1,
      activitiesCount: 2,
      days: [
        {
          id: 'day-1',
          itineraryId: 'itin-1',
          dayNumber: 1,
          date: null,
          title: 'Tokyo East',
          description: null,
          notes: null,
          activityCount: 2,
          activities: [
            {
              id: 'a1',
              dayId: 'day-1',
              orderIndex: 0,
              title: 'Senso-ji Temple',
              description: null,
              activityType: 'attraction',
              startTime: '09:00',
              endTime: '11:00',
              durationMinutes: 120,
              locationName: 'Asakusa',
              locationAddress: null,
              latitude: 35.7148,
              longitude: 139.7967,
              costAmount: 0,
              currency: 'USD',
              sourceEvidenceIds: [],
              isCustom: false,
              isManuallyEdited: false,
              manuallyEditedFields: [],
              isMustVisit: false,
              metadata: {},
              createdAt: '2026-01-01T00:00:00Z',
              updatedAt: '2026-01-01T00:00:00Z',
            },
            {
              id: 'a2',
              dayId: 'day-1',
              orderIndex: 1,
              title: 'Tokyo Skytree',
              description: null,
              activityType: 'attraction',
              startTime: '11:20',
              endTime: '13:00',
              durationMinutes: 100,
              locationName: 'Sumida',
              locationAddress: null,
              latitude: 35.7101,
              longitude: 139.8107,
              costAmount: 20,
              currency: 'USD',
              sourceEvidenceIds: [],
              isCustom: false,
              isManuallyEdited: false,
              manuallyEditedFields: [],
              isMustVisit: false,
              metadata: {
                travel_from_prev_duration_minutes: 15,
                travel_from_prev_distance_km: 1.7,
                travel_distance_basis: 'estimated_route',
                travel_mode: 'public_transport',
              },
              createdAt: '2026-01-01T00:00:00Z',
              updatedAt: '2026-01-01T00:00:00Z',
            },
          ],
          createdAt: '2026-01-01T00:00:00Z',
          updatedAt: '2026-01-01T00:00:00Z',
        },
      ],
      generationMetadata: {},
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    };

    const itinHtml = renderToStaticMarkup(
      React.createElement(ItineraryView, {
        tripId: null,
        guestSessionId: null,
        research: { job: null, result: apiResearchToResult(makeApiResearch()) },
        initialItinerary: itinerary,
        onGoToChat: vi.fn(),
      })
    );
    expect(itinHtml).toContain('1.7 km, est. route');

    const sharedSnapshot: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-01-01T00:00:00Z',
      expires_at: null,
      overview: {
        display_name: 'Delhi to Japan',
        destination: 'Japan',
        destination_hierarchy: {
          name: 'Japan',
          normalized_name: 'Japan',
          location_type: 'country',
          country_code: 'JP',
          country_name: 'Japan',
        },
        confirmed_destinations: ['Tokyo'],
        destination_scope_mode: 'multi_region',
        departure_location: 'Delhi',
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
      highlights: ['Tokyo'],
      budget: null,
      accommodation: null,
      itinerary: {
        version_number: 1,
        status: 'draft',
        title: 'Japan Explorer',
        description: null,
        total_cost: 20,
        currency: 'USD',
        finalized_at: null,
        warnings: [],
        days: [
          {
            day_number: 1,
            date: null,
            title: 'Tokyo East',
            description: null,
            notes: null,
            theme: null,
            geographic_zone: 'Asakusa',
            activities: [
              {
                order_index: 1,
                title: 'Tokyo Skytree',
                description: null,
                activity_type: 'attraction',
                start_time: '11:20',
                end_time: '13:00',
                duration_minutes: 100,
                location_name: 'Sumida',
                location_address: null,
                latitude: 35.7101,
                longitude: 139.8107,
                travel_from_prev_duration_minutes: 15,
                travel_from_prev_distance_km: 1.7,
                travel_distance_basis: 'estimated_route',
                cost_amount: 20,
                currency: 'USD',
              },
            ],
          },
        ],
        budget_analysis: null,
      },
      booking_readiness: null,
      bookings: [],
      practical_info: null,
      research_notes: [],
      sources: [],
      last_researched_at: null,
      pricing_disclaimer: 'Estimated',
    };

    const sharedHtml = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'share-tok-1',
        initialData: sharedSnapshot,
      })
    );
    expect(sharedHtml).toContain('country');
    expect(sharedHtml).toContain('Confirmed stops:');
    expect(sharedHtml).toContain('Tokyo');
    expect(sharedHtml).toContain('1.7 km, approx. route');
  });
});
