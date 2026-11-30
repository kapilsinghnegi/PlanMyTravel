import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { ResearchResults } from '../research-results';
import { apiResearchToResult } from '../../services/research-mapping';
import type { ApiResearchContent } from '../../types/api';

function makeApiContent(
  overrides: Partial<ApiResearchContent> = {}
): ApiResearchContent {
  return {
    destination: 'Ahmedabad',
    overview: 'Historic walled city and textile hub.',
    highlights: ['Sabarmati Ashram'],
    insights: [],
    attractions: [],
    local_experiences: [],
    restaurants: [],
    day_trips: [],
    transportation: { overview: 'Rail and air connections.', options: [] },
    accommodation: {
      overview: 'Stays across Sabarmati and Navrangpura.',
      areas: [],
      recommended_tier: 'midrange',
      tier_recommendation_reason:
        'Midrange tier fits cleanly within your ₹50,000 total trip budget.',
      hotels: [
        {
          id: 'h-budget',
          name: 'Sabarmati Budget Stay',
          area: 'Ashram Road',
          accommodation_type: 'Guesthouse',
          price_per_night: 2200,
          currency: 'INR',
          price_scope: 'per_room_per_night',
          pricing_unit: 'per_room_per_night',
          total_stay_price: 4400,
          nights: 2,
          rooms: 1,
          guests: 2,
          tier: 'budget',
          price_status: 'sourced_indicative',
          confidence_status: 'estimated',
          taxes_note: 'Excludes taxes and local fees',
          booking_links: [
            {
              label: 'Search Booking.com',
              url: 'https://www.booking.com/searchresults.html?ss=Ahmedabad',
              provider: 'Booking.com',
              link_type: 'search',
              is_search_link: true,
            },
          ],
          source_ids: ['s1'],
        },
        {
          id: 'h-mid',
          name: 'Lemon Tree Premier',
          area: 'Sabarmati Riverfront',
          accommodation_type: 'Hotel',
          price_per_night: 4800,
          currency: 'INR',
          price_scope: 'per_room_per_night',
          pricing_unit: 'per_room_per_night',
          total_stay_price: 9600,
          nights: 2,
          rooms: 1,
          guests: 2,
          tier: 'midrange',
          price_status: 'verified_offer',
          confidence_status: 'verified',
          taxes_note: 'All taxes included',
          last_checked_at: '2026-12-04T10:00:00Z',
          booking_links: [
            {
              label: 'Search Booking.com',
              url: 'https://www.booking.com/searchresults.html?ss=Lemon+Tree+Ahmedabad',
              provider: 'Booking.com',
              link_type: 'search',
              is_search_link: true,
            },
          ],
          source_ids: ['s1'],
        },
      ],
      tiers: [
        {
          tier: 'budget',
          label: 'Budget',
          nightly_min: 2200,
          nightly_max: 2200,
          total_stay_min: 4400,
          total_stay_max: 4400,
          currency: 'INR',
          nights: 2,
          rooms: 1,
          guests: 2,
          price_status: 'sourced_indicative',
          confidence_status: 'estimated',
          option_count: 1,
          is_recommended_tier: false,
          budget_fit: 'within_budget',
          is_estimated: true,
          explanation: 'Indicative budget stay total.',
          assumptions: [],
        },
        {
          tier: 'midrange',
          label: 'Midrange',
          nightly_min: 4800,
          nightly_max: 4800,
          total_stay_min: 9600,
          total_stay_max: 9600,
          currency: 'INR',
          nights: 2,
          rooms: 1,
          guests: 2,
          price_status: 'verified_offer',
          confidence_status: 'verified',
          option_count: 1,
          is_recommended_tier: true,
          budget_fit: 'within_budget',
          is_estimated: false,
          explanation: 'Verified midrange option.',
          assumptions: [],
        },
        {
          tier: 'premium',
          label: 'Premium',
          nightly_min: null,
          nightly_max: null,
          total_stay_min: null,
          total_stay_max: null,
          currency: 'INR',
          nights: 2,
          rooms: 1,
          guests: 2,
          price_status: 'unavailable',
          confidence_status: 'unknown',
          option_count: 0,
          is_recommended_tier: false,
          budget_fit: 'insufficient_evidence',
          is_estimated: true,
          explanation: 'Reliable premium rates could not be verified.',
          assumptions: [],
          booking_links: [
            {
              label: 'Search Booking.com',
              url: 'https://www.booking.com/searchresults.html?ss=luxury+hotels+Ahmedabad',
              provider: 'Booking.com',
              link_type: 'search',
              is_search_link: true,
            },
          ],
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
      currency: 'INR',
      total_estimate: 26600,
      per_person_estimate: 13300,
      stated_budget: { amount: 50000, currency: 'INR', basis: 'total' },
      within_budget: true,
      completeness_status: 'complete',
      remaining_budget: 23400,
      accommodation_estimate: 9600,
      budget_fit: 'within_budget',
      budget_fit_explanation:
        'Comfortably within your 50,000 INR total budget.',
      nights: 2,
      rooms: 1,
      travellers: 2,
      breakdown: [
        {
          category: 'Accommodation',
          amount: 9600,
          currency: 'INR',
          scope: 'fixed_total',
          price_source: 'verified',
          note: null,
        },
      ],
      notes: [],
    },
    sources: [],
    synthesis_status: 'complete',
    completeness_status: 'complete',
    research_notes: [],
    schema_version: '2.0',
    pricing_disclaimer: 'Estimates only.',
    ...overrides,
  };
}

describe('ResearchResults accommodation tiers and total trip budget UI', () => {
  it('renders all 3 tiers, recommended badge, verified vs indicative labels, and total vs per-person figures', () => {
    const result = apiResearchToResult(makeApiContent());
    expect(result).not.toBeNull();
    const html = renderToStaticMarkup(
      React.createElement(ResearchResults, { result: result! })
    );

    expect(html).toContain('Budget');
    expect(html).toContain('Midrange');
    expect(html).toContain('Premium');
    expect(html).toContain('Recommended');
    expect(html).toContain('Verified offer');
    expect(html).toContain('Indicative price');
    expect(html).toContain('Price unavailable');
    expect(html).toContain('Estimated total trip cost');
    expect(html).toContain('Per-person equivalent (informational)');
    expect(html).toContain('Total trip budget');
    expect(html).toContain('Within budget');
    expect(html).toContain(
      'https://www.booking.com/searchresults.html?ss=Ahmedabad'
    );
  });

  it('renders over-budget shortfall, adjustment tips, and empty pricing fallback cleanly', () => {
    const overResult = apiResearchToResult(
      makeApiContent({
        budget: {
          currency: 'INR',
          total_estimate: 65000,
          per_person_estimate: 32500,
          stated_budget: { amount: 50000, currency: 'INR', basis: 'total' },
          within_budget: false,
          completeness_status: 'complete',
          shortfall_amount: 15000,
          budget_fit: 'over_budget',
          adjustment_suggestions: ['Choose a Budget-tier stay.'],
          breakdown: [],
          notes: [],
        },
      })
    );
    const overHtml = renderToStaticMarkup(
      React.createElement(ResearchResults, { result: overResult! })
    );
    expect(overHtml).toContain('Over budget');
    expect(overHtml).toContain('Budget shortfall:');
    expect(overHtml).toContain('Practical budget adjustments');
    expect(overHtml).toContain('Insufficient pricing evidence');
  });

  it('renders FX-converted INR equivalent alongside original JPY prices, subtotals, and stale/unavailable warnings', () => {
    const fxResult = apiResearchToResult(
      makeApiContent({
        destination: 'Tokyo, Japan',
        budget: {
          currency: 'INR',
          total_estimate: 142000,
          verified_subtotal: 12000,
          estimated_subtotal: 130000,
          per_person_estimate: 71000,
          stated_budget: { amount: 150000, currency: 'INR', basis: 'total' },
          within_budget: null,
          completeness_status: 'partial',
          missing_categories: ['Food & Dining'],
          unconverted_categories: ['Local Transit'],
          has_stale_fx: true,
          budget_fit: 'estimated_within_budget',
          fx_disclaimer:
            'Converted figures use indicative reference exchange rates (Frankfurter) and may vary at payment.',
          breakdown: [
            {
              category: 'Activities & Entry Fees',
              amount: 12000,
              currency: 'INR',
              original_amount: 20000,
              original_currency: 'JPY',
              converted_amount: 12000,
              fx_rate: 0.6,
              fx_rate_date: '2026-12-06',
              conversion_status: 'stale',
              scope: 'per_person',
              price_source: 'verified',
              note: null,
            },
            {
              category: 'Local Transit',
              amount: null,
              currency: 'JPY',
              original_amount: 3000,
              original_currency: 'JPY',
              conversion_status: 'unavailable',
              scope: 'daily',
              price_source: 'estimated',
              note: null,
            },
          ],
          notes: [],
        },
      })
    );
    const html = renderToStaticMarkup(
      React.createElement(ResearchResults, { result: fxResult! })
    );
    expect(html).toContain('Estimated within budget (partial/indicative)');
    expect(html).toContain('Verified:');
    expect(html).toContain('Estimated:');
    expect(html).toContain('Unconverted currency categories');
    expect(html).toContain('Stale exchange rate detected');
    expect(html).toContain('FX unavailable');
    expect(html).toContain('Orig:');
    expect(html).toContain('Frankfurter');
  });
});
