import { describe, expect, it } from 'vitest';

import { buildSuggestions } from '../chat-suggestions';
import { apiRequirementsToProfile } from '../trip-mapping';
import { emptyProfile } from '../../types';
import type { ApiRequirements } from '../../types/api';
import type { SuggestionContext } from '../chat-suggestions';

const completeRequirements: ApiRequirements = {
  destination: 'Japan',
  duration_days: 5,
  travel_dates: {
    precision: 'month',
    start_date: null,
    end_date: null,
    month: 12,
    year: null,
    description: null,
  },
  departure_location: 'India',
  travellers: 1,
  budget: { amount: 100000, currency: 'INR', basis: null },
  interests: null,
  travel_style: null,
  accommodation_preference: null,
  special_requirements: null,
};

function context(overrides: Partial<SuggestionContext> = {}): SuggestionContext {
  return {
    collectionStatus: 'collecting',
    currentQuestion: null,
    profile: emptyProfile(),
    isSending: false,
    lastRole: 'assistant',
    researchStarted: false,
    hasResearchResult: false,
    ...overrides,
  };
}

describe('chat suggestions', () => {
  it('offers the current question quick replies while collecting', () => {
    const suggestions = buildSuggestions(
      context({
        currentQuestion: {
          field: 'travellers',
          label: 'Travellers',
          question: 'How many people are travelling?',
          quickReplies: ['Solo', 'Couple'],
          type: 'choice',
        },
      })
    );

    expect(suggestions).toEqual(['Solo', 'Couple']);
  });

  it('renders no suggestions when the assistant has not asked yet', () => {
    expect(buildSuggestions(context({ lastRole: 'user' }))).toEqual([]);
    expect(buildSuggestions(context({ isSending: true }))).toEqual([]);
    expect(buildSuggestions(context())).toEqual([]);
  });

  it('does not duplicate confirmation actions in the suggestion list', () => {
    expect(buildSuggestions(context({ collectionStatus: 'confirming' }))).toEqual(
      []
    );
  });

  it('derives optional preference suggestions from the trip context', () => {
    const suggestions = buildSuggestions(
      context({
        collectionStatus: 'confirmed',
        profile: apiRequirementsToProfile(completeRequirements, 'collecting_optional'),
      })
    );

    expect(suggestions).toContain('Start researching');
    expect(suggestions).toContain('Skip preferences');
    expect(suggestions).toContain('Local food and culture');
    expect(suggestions.length).toBeLessThanOrEqual(5);
  });

  it('hides optional suggestions once research is started or complete', () => {
    const profile = apiRequirementsToProfile(
      completeRequirements,
      'collecting_optional'
    );

    expect(
      buildSuggestions(
        context({
          collectionStatus: 'confirmed',
          profile,
          researchStarted: true,
        })
      )
    ).toEqual([]);
    expect(
      buildSuggestions(
        context({
          collectionStatus: 'confirmed',
          profile,
          hasResearchResult: true,
        })
      )
    ).toEqual([]);
  });

  it('does not suggest a preference that is already saved', () => {
    const suggestions = buildSuggestions(
      context({
        collectionStatus: 'confirmed',
        profile: apiRequirementsToProfile(
          { ...completeRequirements, interests: ['Food'], travel_style: 'relaxed' },
          'collecting_optional'
        ),
      })
    );

    expect(suggestions).not.toContain('Local food and culture');
    expect(suggestions).not.toContain('A relaxed pace');
  });
});
