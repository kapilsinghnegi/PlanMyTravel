import { describe, expect, it } from 'vitest';

import {
  apiRequirementsToProfile,
  applyOptimisticField,
  formatBudget,
  mapTripSummaryResponse,
  profileUpdateToPatch,
} from '../trip-mapping';
import { emptyProfile } from '../../types/trip-profile';
import type { ApiRequirements, ApiTripSummary } from '../../types/api';

const baseRequirements: ApiRequirements = {
  destination: 'Jaipur and Udaipur',
  confirmed_destinations: ['Jaipur', 'Udaipur'],
  duration_days: 7,
  travel_dates: {
    precision: 'flexible',
    start_date: null,
    end_date: null,
    month: null,
    year: null,
    description: 'Flexible',
  },
  departure_location: 'Delhi',
  travellers: 2,
  budget: {
    amount: null,
    currency: null,
    basis: null,
    preference: 'moderate',
  },
  interests: null,
  travel_style: null,
  accommodation_preference: null,
  special_requirements: null,
};

describe('Task P0.5 qualitative budgets & THB formatting', () => {
  it('preserves and formats qualitative budget preferences without inventing amounts', () => {
    const profile = apiRequirementsToProfile(baseRequirements, 'ready_for_research');
    expect(profile.budget.value).toEqual({
      amount: null,
      currency: null,
      scope: null,
      preference: 'moderate',
    });
    expect(profile.budget.status).toBe('confirmed');
    expect(formatBudget(profile.budget.value!)).toBe('Moderate');
    expect(
      formatBudget({
        amount: null,
        currency: 'INR',
        scope: 'total',
        preference: 'low',
      })
    ).toBe('Low (INR) total');
    expect(
      formatBudget({
        amount: null,
        currency: null,
        scope: null,
        preference: 'high',
      })
    ).toBe('High');
  });

  it('passes qualitative strings cleanly through profileUpdateToPatch and optimistic updates', () => {
    expect(profileUpdateToPatch('budget', 'Moderate')).toEqual({
      patch: { budget: 'Moderate' },
    });

    const optimistic = applyOptimisticField(emptyProfile(), 'budget', {
      amount: null,
      currency: null,
      scope: null,
      preference: 'moderate',
    });
    expect(optimistic.budget.value?.preference).toBe('moderate');
    expect(optimistic.budget.value?.amount).toBeNull();
  });

  it('renders qualitative budget labels on trip summaries and formats THB/INR/USD cleanly', () => {
    const summary: ApiTripSummary = {
      id: 'trip-1',
      guest_session_id: 'guest-1',
      display_name: 'Delhi to Bangkok',
      status: 'ready_for_research',
      lifecycle_status: 'active',
      departure_location: 'Delhi',
      destination: 'Bangkok',
      travel_dates: baseRequirements.travel_dates,
      duration_days: 5,
      travellers: 2,
      budget: { amount: null, currency: null, basis: null, preference: 'moderate' },
      destination_image_url: null,
      has_research: false,
      has_itinerary: false,
      finalized_version_number: null,
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    };
    expect(mapTripSummaryResponse(summary).budgetLabel).toBe('Moderate');

    const thbLabel = formatBudget({ amount: 25000, currency: 'THB', scope: null });
    expect(thbLabel).toMatch(/THB|฿/);
    expect(formatBudget({ amount: 100000, currency: 'INR', scope: null })).toBe(
      '₹1,00,000'
    );
    expect(formatBudget({ amount: 1200, currency: 'USD', scope: null })).toBe(
      '$1,200'
    );
  });
});
