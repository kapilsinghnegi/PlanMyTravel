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

import { TripContextPanel, editPrefill } from '../trip-context-panel';
import {
  ResearchBudgetSummary,
  ResearchTransportation,
} from '../research-results';
import { SharedTripView } from '../shared-trip-view';
import {
  apiResearchToResult,
  feasibilityStatusLabel,
  routeSupportStatusLabel,
  scheduleStatusLabel,
} from '../../services/research-mapping';
import type {
  ApiResearchContent,
  ApiSharedItineraryBudgetSummary,
  ApiSharedResearchBudgetSummary,
  ApiSharedTripResponse,
} from '../../types/api';
import type {
  ResearchBudget,
  ResearchTransportation as ResearchTransportationModel,
  TripProfile,
  TripProfileField,
  FieldStatus,
} from '../../types';

function field<T>(
  value: T | null,
  status: FieldStatus = 'known'
): TripProfileField<T> {
  return {
    value,
    status,
    source: status === 'unknown' ? null : 'user',
    updatedAt: new Date('2026-12-01T00:00:00Z'),
  };
}

function makeProfile(overrides: Partial<TripProfile> = {}): TripProfile {
  return {
    destination: field('Jaipur'),
    duration: field('3 days'),
    travelDates: field('Next month'),
    departureLocation: field('Delhi'),
    travellers: field(2),
    budget: field({ amount: 40000, currency: 'INR', scope: 'total' }),
    interests: field(['Heritage', 'Food']),
    travelStyle: field('Moderate'),
    accommodationPreference: field('Heritage hotels'),
    specialRequirements: field<string[]>([], 'unknown'),
    ...overrides,
  };
}

function makeApiResearch(): ApiResearchContent {
  return {
    destination: 'Jaipur',
    overview: 'Historic city.',
    highlights: [],
    insights: [],
    attractions: [],
    local_experiences: [],
    transportation: {
      overview: 'Rail and road options.',
      options: [
        {
          mode: 'Bus',
          description: 'Mountain bus service.',
          cost_estimate: null,
          tips: null,
          feasibility_status: 'seasonal_or_conditional',
          feasibility_note: 'Pass may close in winter.',
          source_ids: [],
        },
      ],
      routes: [
        {
          id: 'route-1',
          mode: 'Train',
          departure_location: 'Delhi',
          arrival_location: 'Jaipur',
          operator: 'Indian Railways',
          price_currency: 'INR',
          feasibility_status: 'infeasible',
          feasibility_note: 'No continuous corridor.',
          route_support_status: 'unverified',
          schedule_status: 'unavailable',
          road_routing: {
            provider_id: 'osm',
            source_url: 'https://router.project-osrm.org/route/v1/driving/1,2;3,4',
            estimated_distance: 280000,
            distance_unit: 'meters',
            estimated_duration: 12600,
            duration_unit: 'seconds',
            reliability: 'estimated',
            caveats: ['Traffic not modeled.'],
          },
          segments: [
            {
              origin: 'Delhi',
              destination: 'Jaipur',
              mode: 'train',
              operator: 'Indian Railways',
              duration_note: '4h 30m',
              schedule_status: 'unavailable',
              road_routing: {
                provider_id: 'osm',
                source_url: 'https://router.project-osrm.org/route/v1/driving/1,2;3,4',
                estimated_distance: 1200,
                distance_unit: 'meters',
                estimated_duration: 900,
                duration_unit: 'seconds',
                caveats: ['Seasonal pass.'],
              },
            },
          ],
          source_ids: [],
        },
      ],
    },
    accommodation: { overview: 'Stay centrally.', areas: [] },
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
      currency: 'INR',
      total_estimate: null,
      per_person_estimate: null,
      breakdown: [],
      notes: [],
      stated_budget: null,
      within_budget: null,
    },
    sources: [],
    synthesis_status: 'complete',
    research_notes: [],
    schema_version: '2.0',
    pricing_disclaimer: 'Estimates only.',
  };
}

describe('P0.4 accuracy and presentation fixes', () => {
  it('F-09 maps and renders transport reliability, segments, and road routing metadata', () => {
    expect(feasibilityStatusLabel('multimodal_required')).toBe(
      'Multimodal required'
    );
    expect(routeSupportStatusLabel('supported')).toBe('Route supported');
    expect(scheduleStatusLabel('verified')).toBe('Schedule verified');

    const mapped = apiResearchToResult(makeApiResearch());
    expect(mapped).not.toBeNull();
    const route = mapped?.transportation.routes?.[0];
    expect(route?.feasibilityStatus).toBe('infeasible');
    expect(route?.feasibilityNote).toBe('No continuous corridor.');
    expect(route?.routeSupportStatus).toBe('unverified');
    expect(route?.scheduleStatus).toBe('unavailable');
    expect(route?.roadRouting?.estimatedDistance).toBe(280000);
    expect(route?.roadRouting?.distanceUnit).toBe('meters');
    expect(route?.roadRouting?.caveats).toEqual(['Traffic not modeled.']);
    expect(route?.segments?.[0]?.operator).toBe('Indian Railways');
    expect(route?.segments?.[0]?.roadRouting?.caveats).toEqual([
      'Seasonal pass.',
    ]);
    const option = mapped?.transportation.options?.[0];
    expect(option?.feasibilityStatus).toBe('seasonal_or_conditional');
    expect(option?.feasibilityNote).toBe('Pass may close in winter.');

    const html = renderToStaticMarkup(
      React.createElement(ResearchTransportation, {
        transportation: mapped!.transportation,
      })
    );
    expect(html).toContain('Infeasible');
    expect(html).toContain('Route unverified');
    expect(html).toContain('Schedule unavailable');
    expect(html).toContain('No continuous corridor.');
    expect(html).toContain('Road estimate: 280.0 km');
    expect(html).toContain('3 h 30 min');
    expect(html).toContain('Traffic not modeled.');
    expect(html).toContain('Journey segments');
    expect(html).toContain('Train: Delhi');
    expect(html).toContain('Indian Railways');
    expect(html).toContain('Seasonal pass.');
    expect(html).toContain('Seasonal / conditional');
    expect(html).toContain('Pass may close in winter.');
  });

  it('F-19 renders insufficient-pricing states instead of $0 and never injects USD', () => {
    const emptyBudget: ResearchBudget = {
      currency: null,
      totalEstimate: null,
      perPersonEstimate: null,
      breakdown: [
        {
          category: 'Activities & Entry Fees',
          amount: null,
          currency: null,
          isMissing: true,
          note: 'Not verified',
        },
      ],
      notes: [],
      statedBudget: null,
      withinBudget: null,
      completenessStatus: 'incomplete',
    };
    const budgetHtml = renderToStaticMarkup(
      React.createElement(ResearchBudgetSummary, { budget: emptyBudget })
    );
    expect(budgetHtml).toContain('Insufficient pricing evidence');
    expect(budgetHtml).toContain('Unverified');
    expect(budgetHtml).not.toContain('$0');
    expect(budgetHtml).not.toContain('USD');

    const sharedBudget: ApiSharedResearchBudgetSummary = {
      currency: null,
      total_estimate: null,
      per_person_estimate: null,
      stated_budget: null,
      within_budget: null,
      completeness_status: 'partial',
      missing_categories: [],
      unpriced_categories: [],
      unconverted_categories: [],
      remaining_budget: null,
      shortfall_amount: null,
      accommodation_estimate: null,
      accommodation_estimate_min: null,
      accommodation_estimate_max: null,
      budget_fit: 'insufficient_evidence',
      budget_fit_explanation: null,
      adjustment_suggestions: [],
      assumptions: [],
      nights: null,
      rooms: null,
      travellers: null,
      breakdown: [
        {
          category: 'Activities',
          amount: 1200,
          amount_min: null,
          amount_max: null,
          currency: null,
          scope: 'one_time',
          pricing_basis: null,
          price_source: null,
          confidence_status: null,
          calculation_label: null,
          assumption_note: null,
          is_missing: false,
          note: null,
        },
      ],
      notes: [],
    };
    const payload: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-12-01T00:00:00Z',
      expires_at: null,
      overview: {
        display_name: 'Jaipur Trip',
        destination: 'Jaipur',
        departure_location: 'Delhi',
        duration_days: 2,
        duration_nights: 1,
        travel_dates: null,
        travellers: 1,
        rooms: 1,
        travel_style: null,
        accommodation_preference: null,
        interests: [],
        special_requirements: [],
        stated_budget: { amount: 2500, currency: null, basis: 'total' },
      },
      research_overview: null,
      highlights: [],
      budget: sharedBudget,
      accommodation: null,
      itinerary: null,
      practical_info: null,
      research_notes: [],
      sources: [],
      last_researched_at: null,
      pricing_disclaimer: 'Estimates only.',
    };
    const sharedHtml = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'tok',
        initialData: payload,
      })
    );
    expect(sharedHtml).toContain('Insufficient pricing evidence');
    expect(sharedHtml).toContain('1,200');
    expect(sharedHtml).not.toContain('$');
    expect(sharedHtml).not.toContain('USD');

    const itineraryBudget: ApiSharedItineraryBudgetSummary = {
      total_estimated_cost: null,
      per_person_estimate: null,
      budget_limit: null,
      currency: '',
      completeness_status: 'incomplete',
      is_within_budget: null,
      deviation_amount: 0,
      remaining_budget: null,
      nights: null,
      rooms: null,
      travellers: 1,
      assumptions: [],
      missing_categories: [],
      explanation: null,
      suggestions: [],
      breakdown: [],
    };
    const itineraryPayload: ApiSharedTripResponse = {
      ...payload,
      budget: null,
      itinerary: {
        version_number: 1,
        status: 'draft',
        title: 'Jaipur Draft',
        description: null,
        total_cost: 20,
        currency: 'USD',
        finalized_at: null,
        warnings: [],
        days: [],
        budget_analysis: itineraryBudget,
      },
    };
    const itineraryHtml = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'tok-2',
        initialData: itineraryPayload,
      })
    );
    expect(itineraryHtml).toContain('Unavailable');
    expect(itineraryHtml).not.toContain('$20');
    expect(itineraryHtml).not.toContain('>20<');
  });

  it('F-34 clears placeholder edit prefill, uses semantic confirmed badge, and avoids USD fallback', () => {
    const profile = makeProfile({
      duration: field<string>(null, 'unknown'),
      specialRequirements: field<string[]>([], 'unknown'),
      destination: field('Jaipur', 'confirmed'),
    });
    const html = renderToStaticMarkup(
      React.createElement(TripContextPanel, {
        profile,
        initialPrompt: 'Plan Jaipur',
        onClose: vi.fn(),
        onUpdate: vi.fn(),
        editField: 'duration',
        setEditField: vi.fn(),
      })
    );
    expect(html).toContain('bg-accent-soft text-accent border-accent/20');
    expect(html).not.toContain('bg-success/10');

    expect(editPrefill(field<string>(null, 'unknown'), 'Not specified yet')).toBe(
      ''
    );
    expect(editPrefill(field<string[]>([], 'unknown'), 'None')).toBe('');
    expect(editPrefill(field<string[]>(['Window seat']), 'Window seat')).toBe(
      'Window seat'
    );

    const transport: ResearchTransportationModel = {
      overview: 'Options.',
      options: [],
      routes: [],
      transfers: [],
    };
    const transportHtml = renderToStaticMarkup(
      React.createElement(ResearchTransportation, {
        transportation: transport,
      })
    );
    expect(transportHtml).not.toContain('USD');

    const targetOnly: ApiSharedTripResponse = {
      is_read_only: true,
      shared_at: '2026-12-01T00:00:00Z',
      expires_at: null,
      overview: {
        display_name: 'Jaipur Trip',
        destination: 'Jaipur',
        departure_location: 'Delhi',
        duration_days: 2,
        duration_nights: 1,
        travel_dates: null,
        travellers: 1,
        rooms: 1,
        travel_style: null,
        accommodation_preference: null,
        interests: [],
        special_requirements: [],
        stated_budget: { amount: 2500, currency: null, basis: 'total' },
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
    };
    const targetHtml = renderToStaticMarkup(
      React.createElement(SharedTripView, {
        token: 'tok-target',
        initialData: targetOnly,
      })
    );
    expect(targetHtml).toContain('Target budget: 2,500 total');
    expect(targetHtml).not.toContain('$');
    expect(targetHtml).not.toContain('USD');
  });
});
