import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import {
  AttractionsView,
  ResearchView,
} from '../trip-sections';
import {
  mapResearchResponse,
  researchViewState,
} from '../../services/research-mapping';
import type { ResearchResult, ResearchState } from '../../types';

function makeResult(overrides: Partial<ResearchResult> = {}): ResearchResult {
  return {
    destination: 'Jaipur',
    overview: 'Historic pink city with forts and bazaars.',
    highlights: ['Amber Fort', 'Hawa Mahal'],
    insights: [{ title: 'Season', detail: 'Oct-Mar is mild.' }],
    attractions: [
      {
        id: 'att-amer',
        name: 'Amer Fort',
        category: 'Landmark',
        description: 'Hilltop fort above Maota Lake.',
        location: 'Amer',
        estimatedDuration: '2 hours',
        priceNote: 'INR 500',
        bestTime: 'Morning',
        sourceIds: ['s1'],
      },
    ],
    localExperiences: [],
    restaurants: [],
    dayTrips: [],
    transportation: {
      overview: 'Trains and flights from Delhi.',
      options: [],
      routes: [],
      transfers: [],
    },
    accommodation: {
      overview: 'Heritage havelis in MI Road.',
      areas: [],
      hotels: [],
    },
    practicalInfo: {
      visa: null,
      safety: 'Standard precautions.',
      health: null,
      money: 'INR cash and UPI widely accepted.',
      connectivity: 'Good 4G/5G coverage.',
      localCustoms: null,
      bestTimeToVisit: 'October to March',
      packing: null,
      sourceIds: ['s1'],
    },
    budget: {
      currency: 'INR',
      totalEstimate: 21000,
      perPersonEstimate: 21000,
      breakdown: [],
      notes: [],
      statedBudget: { amount: 25000, currency: 'INR', basis: 'total' },
      withinBudget: true,
      completenessStatus: 'complete',
    },
    sources: [],
    categoryStatuses: [
      {
        category: 'insights',
        status: 'completed',
        completeness: 'complete',
        message: null,
        optionCount: 3,
        lastResearchedAt: '2026-11-27T10:00:00Z',
        retryable: true,
      },
      {
        category: 'attractions',
        status: 'failed',
        completeness: 'failed',
        message: 'No attractions discovered yet.',
        optionCount: 0,
        lastResearchedAt: '2026-11-27T10:00:00Z',
        retryable: true,
      },
    ],
    synthesisStatus: 'complete',
    completenessStatus: 'partial',
    researchNotes: [],
    lastResearchedAt: '2026-11-27T10:00:00Z',
    schemaVersion: '2.0',
    pricingDisclaimer: 'Estimates only.',
    ...overrides,
  };
}

describe('ResearchView & AttractionsView reliability behaviors', () => {
  it('shows Research again and Explore attractions on completed research and preserves prior results during refresh failure', () => {
    const state: ResearchState = {
      job: {
        id: 'job-2',
        tripId: 'trip-1',
        status: 'failed',
        runType: 'full',
        failureReason: 'Search timed out briefly.',
        createdAt: '2026-11-27T11:00:00Z',
        updatedAt: '2026-11-27T11:01:00Z',
      },
      result: makeResult(),
      outdatedCategories: {
        accommodation: 'Trip budget changed',
        pricing: 'Trip budget changed',
      },
    };

    const html = renderToStaticMarkup(
      React.createElement(ResearchView, {
        research: state,
        researchOutdated: true,
        researchError: null,
        onRefreshResearch: vi.fn(),
        onRetryCategory: vi.fn(),
        onExploreAttractions: vi.fn(),
        onGoToChat: vi.fn(),
      })
    );

    expect(html).toContain('Research again');
    expect(html).toContain('Explore attractions');
    expect(html).toContain('Your previous research results are preserved below.');
    expect(html).toContain('Research for Jaipur');
    expect(html).toContain('Retry accommodation');
    expect(html).toContain('Retry pricing');
  });

  it('shows incomplete attractions state with category retry when attractions are empty', () => {
    const state: ResearchState = {
      job: {
        id: 'job-1',
        tripId: 'trip-1',
        status: 'completed',
        createdAt: '2026-11-27T10:00:00Z',
        updatedAt: '2026-11-27T10:05:00Z',
      },
      result: makeResult({ attractions: [] }),
    };

    const html = renderToStaticMarkup(
      React.createElement(ResearchView, {
        research: state,
        researchOutdated: false,
        researchError: null,
        onRefreshResearch: vi.fn(),
        onRetryCategory: vi.fn(),
        onGoToChat: vi.fn(),
      })
    );

    expect(html).toContain('Attractions need attention');
    expect(html).toContain('Retry attractions');
  });

  it('renders selection controls and flags unconfirmed selections after refresh in AttractionsView', () => {
    const state: ResearchState = {
      job: {
        id: 'job-3',
        tripId: 'trip-1',
        status: 'completed',
        createdAt: '2026-11-27T12:00:00Z',
        updatedAt: '2026-11-27T12:05:00Z',
      },
      result: makeResult(),
      attractionSelections: [
        {
          attractionId: 'att-amer',
          name: 'Amer Fort',
          state: 'must_visit',
          matchedInResearch: true,
          isUnconfirmed: false,
        },
        {
          attractionId: 'att-old',
          name: 'Nahargarh Fort',
          state: 'selected',
          matchedInResearch: false,
          isUnconfirmed: true,
        },
      ],
    };

    const html = renderToStaticMarkup(
      React.createElement(AttractionsView, {
        research: state,
        onRetryCategory: vi.fn(),
        onUpdateAttractionSelection: vi.fn(),
        onGoToResearch: vi.fn(),
        onGoToChat: vi.fn(),
      })
    );

    expect(html).toContain('Amer Fort');
    expect(html).toContain('Must visit');
    expect(html).toContain('Include');
    expect(html).toContain('Skip');
    expect(html).toContain('Saved attractions needing review');
    expect(html).toContain('Nahargarh Fort');
    expect(html).toContain('Unconfirmed after refresh');
  });

  it('maps Task 5.4.2 response fields cleanly', () => {
    const mapped = mapResearchResponse({
      job: {
        id: 'job-4',
        trip_id: 'trip-1',
        status: 'processing',
        run_type: 'category_retry',
        target_category: 'attractions',
        previous_result_id: 'res-1',
        created_at: '2026-11-27T10:00:00Z',
        updated_at: '2026-11-27T10:01:00Z',
      },
      result: null,
      outdated_categories: { pricing: 'Trip budget changed' },
      attraction_selections: [
        {
          attraction_id: 'att-amer',
          name: 'Amer Fort',
          state: 'must_visit',
          matched_in_research: false,
          is_unconfirmed: true,
        },
      ],
      operation_outcome: {
        status: 'running',
        run_type: 'category_retry',
        target_category: 'attractions',
        preserved_previous_result: true,
        reused_active_job: false,
        message: 'Refreshing attractions...',
      },
    });

    expect(mapped.job?.targetCategory).toBe('attractions');
    expect(mapped.outdatedCategories?.pricing).toBe('Trip budget changed');
    expect(mapped.attractionSelections?.[0].isUnconfirmed).toBe(true);
    expect(mapped.operationOutcome?.preservedPreviousResult).toBe(true);
    expect(researchViewState(mapped)).toEqual({
      active: true,
      failed: false,
      hasResult: false,
    });
  });
});
