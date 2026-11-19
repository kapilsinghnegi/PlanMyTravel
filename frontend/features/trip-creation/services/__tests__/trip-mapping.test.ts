import { describe, expect, it } from 'vitest';

import type { ApiRequirements } from '../../types/api';
import {
  apiMessagesToChatMessages,
  apiNextQuestionToQuestion,
  apiRequirementsToProfile,
  apiStatusToCollectionStatus,
  applyOptimisticField,
  formatBudget,
  formatTravelDates,
  profileUpdateToPatch,
} from '../trip-mapping';

const requirements: ApiRequirements = {
  destination: 'Japan',
  duration_days: 5,
  travel_dates: {
    precision: 'month',
    start_date: null,
    end_date: null,
    month: 12,
    year: null,
    description: 'December',
  },
  departure_location: 'India',
  travellers: 1,
  budget: {
    amount: 100000,
    currency: 'INR',
    basis: null,
  },
  interests: null,
  travel_style: null,
  accommodation_preference: null,
  special_requirements: null,
};

describe('trip mapping', () => {
  it('maps backend requirements without confusing destination and departure', () => {
    const profile = apiRequirementsToProfile(requirements, 'collecting');

    expect(profile.destination.value).toBe('Japan');
    expect(profile.departureLocation.value).toBe('India');
    expect(profile.duration.value).toBe('5 days');
    expect(profile.travelDates.value).toBe('December');
    expect(profile.travellers.value).toBe(1);
    expect(profile.budget.value).toEqual({
      amount: 100000,
      currency: 'INR',
      scope: null,
    });
  });

  it('does not present an empty travel-date object as known', () => {
    const profile = apiRequirementsToProfile(
      {
        ...requirements,
        travel_dates: {
          precision: 'unknown',
          start_date: null,
          end_date: null,
          month: null,
          year: null,
          description: null,
        },
      },
      'collecting'
    );

    expect(profile.travelDates.value).toBeNull();
    expect(profile.travelDates.status).toBe('unknown');
  });

  it('maps backend states to the existing collection UI states', () => {
    expect(apiStatusToCollectionStatus('collecting')).toBe('collecting');
    expect(apiStatusToCollectionStatus('awaiting_confirmation')).toBe(
      'confirming'
    );
    expect(apiStatusToCollectionStatus('collecting_optional')).toBe(
      'confirmed'
    );
    expect(apiStatusToCollectionStatus('ready_for_research')).toBe('confirmed');
  });

  it('confirms essential fields but keeps optional preferences known', () => {
    const profile = apiRequirementsToProfile(
      {
        ...requirements,
        interests: ['Food'],
        special_requirements: [],
      },
      'collecting_optional'
    );

    expect(profile.destination.status).toBe('confirmed');
    expect(profile.budget.status).toBe('confirmed');
    expect(profile.interests.status).toBe('known');
    expect(profile.interests.value).toEqual(['Food']);
    expect(profile.specialRequirements.status).toBe('known');
    expect(profile.specialRequirements.value).toEqual([]);
  });

  it('does not treat optional fields as confirmed before confirmation', () => {
    const profile = apiRequirementsToProfile(
      { ...requirements, interests: ['Food'] },
      'awaiting_confirmation'
    );

    expect(profile.destination.status).toBe('known');
    expect(profile.interests.status).toBe('known');
  });

  it('keeps an unknown budget basis unknown', () => {
    expect(
      formatBudget({ amount: 100000, currency: 'INR', scope: null })
    ).toBe('₹1,00,000');
    expect(
      formatBudget({ amount: 100000, currency: 'INR', scope: 'per person' })
    ).toBe('₹1,00,000 per person');
  });

  it('formats exact date ranges for the trip details panel', () => {
    expect(
      formatTravelDates({
        precision: 'range',
        start_date: '2026-12-05',
        end_date: '2026-12-10',
        month: 12,
        year: 2026,
        description: null,
      })
    ).toBe('5 Dec 2026 – 10 Dec 2026');
  });

  it('validates panel duration edits', () => {
    expect(profileUpdateToPatch('duration', '7 days')).toEqual({
      patch: { duration_days: 7 },
    });
    expect(profileUpdateToPatch('duration', 'soon').error).toBeTruthy();
    expect(profileUpdateToPatch('duration', null)).toEqual({
      patch: { duration_days: null },
    });
    expect(profileUpdateToPatch('travellers', null)).toEqual({
      patch: { travellers: null },
    });
  });

  it('maps backend next questions for quick replies', () => {
    expect(
      apiNextQuestionToQuestion({
        field: 'travellers',
        label: 'Travellers',
        question: 'How many people are travelling?',
        quick_replies: ['Solo', 'Couple'],
        type: 'choice',
      })
    ).toMatchObject({
      field: 'travellers',
      quickReplies: ['Solo', 'Couple'],
    });

    expect(
      apiNextQuestionToQuestion({
        field: 'duration_days',
        label: 'Duration',
        question: 'How many days?',
        quick_replies: ['3 days', '5 days'],
        type: 'choice',
      })
    ).toMatchObject({
      field: 'duration',
      quickReplies: ['3 days', '5 days'],
    });
  });

  it('deduplicates replayed messages without dropping distinct turns', () => {
    const messages = apiMessagesToChatMessages([
      {
        id: '1',
        role: 'user',
        content: 'Japan please',
        created_at: '2026-11-22T10:00:00Z',
      },
      {
        id: '2',
        role: 'assistant',
        content: 'Lovely — Japan it is.',
        created_at: '2026-11-22T10:00:01Z',
      },
      {
        id: '2',
        role: 'assistant',
        content: 'Lovely — Japan it is.',
        created_at: '2026-11-22T10:00:01Z',
      },
    ]);

    expect(messages.map((message) => message.id)).toEqual(['1', '2']);
  });

  it('collapses consecutive identical turns from a retried request', () => {
    const messages = apiMessagesToChatMessages([
      {
        id: '1',
        role: 'user',
        content: 'Japan please',
        created_at: '2026-11-22T10:00:00Z',
      },
      {
        id: 'local-1',
        role: 'user',
        content: 'Japan please',
        created_at: '2026-11-22T10:00:00Z',
      },
    ]);

    expect(messages).toHaveLength(1);
  });

  it('applies panel edits optimistically and marks them user-sourced', () => {
    const profile = apiRequirementsToProfile(requirements, 'ready_for_research');

    const updated = applyOptimisticField(profile, 'destination', 'Portugal');

    expect(updated.destination.value).toBe('Portugal');
    expect(updated.destination.source).toBe('user');
    expect(updated.destination.status).toBe('confirmed');
    expect(updated.departureLocation.value).toBe('India');
  });

  it('coerces optimistic traveller and interest edits', () => {
    const profile = apiRequirementsToProfile(requirements, 'collecting');

    const travellers = applyOptimisticField(profile, 'travellers', '4 people');
    const interests = applyOptimisticField(profile, 'interests', 'food, museums');

    expect(travellers.travellers.value).toBe(4);
    expect(interests.interests.value).toEqual(['food', 'museums']);
  });
});
