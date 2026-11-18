import { describe, expect, it } from 'vitest';

import {
  applyUpdates,
  extractFromMessage,
} from '../conversation-engine';
import type { FlowOutcome, FlowState } from '../conversation-flow';
import { processUserMessage } from '../conversation-flow';
import { emptyProfile } from '../../types';
import type { TripProfile } from '../../types';
import { RESEARCH_STAGES } from '../../types/research';

function completeProfile(): TripProfile {
  const profile = emptyProfile();
  return applyUpdates(
    profile,
    extractFromMessage(
      '5-day solo trip to Japan from India in March under 1 lakh rupees',
      profile
    )
  );
}

function baseState(overrides: Partial<FlowState> = {}): FlowState {
  return {
    profile: emptyProfile(),
    collectionStatus: 'collecting',
    currentQuestion: null,
    skippedFields: new Set(),
    hasAssistantReply: true,
    ...overrides,
  };
}

function nextState(state: FlowState, outcome: FlowOutcome): FlowState {
  return {
    ...state,
    profile: outcome.profile,
    collectionStatus: outcome.collectionStatus,
    currentQuestion: outcome.currentQuestion,
    hasAssistantReply: true,
  };
}

describe('requirements collection', () => {
  it('asks only for the next missing core detail', () => {
    const outcome = processUserMessage(baseState(), 'I want a trip');

    expect(outcome.collectionStatus).toBe('collecting');
    expect(outcome.currentQuestion?.field).toBe('destination');
    expect(outcome.research).toBeNull();
  });

  it('does not re-ask for information already provided', () => {
    const state = baseState({ profile: completeProfile() });
    const outcome = processUserMessage(state, 'I would also like a relaxed pace');

    expect(outcome.collectionStatus).toBe('confirming');
    expect(outcome.currentQuestion).toBeNull();
    expect(outcome.profile.travelStyle.value).toBe('Relaxed');
    expect(outcome.research).toBeNull();
  });

  it('summarises the trip instead of starting research', () => {
    const outcome = processUserMessage(
      baseState(),
      '5-day solo trip to Japan from India in March under 1 lakh rupees'
    );

    expect(outcome.collectionStatus).toBe('confirming');
    expect(outcome.reply).toContain('Destination: Japan');
    expect(outcome.reply).toContain('₹1,00,000');
    expect(outcome.research).toBeNull();
  });
});

describe('conversational confirmation', () => {
  it('starts research only on an explicit confirmation', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'confirming',
    });
    const outcome = processUserMessage(state, 'yes, go ahead');

    expect(outcome.collectionStatus).toBe('researching');
    expect(outcome.research).toEqual({
      scope: 'full',
      stages: RESEARCH_STAGES,
    });
  });

  it('does not start research when the user says no', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'confirming',
    });
    const outcome = processUserMessage(state, 'no');

    expect(outcome.collectionStatus).toBe('confirming');
    expect(outcome.research).toBeNull();
    expect(outcome.reply.toLowerCase()).toContain('what would you like to change');
  });

  it('revises the summary when a change is requested', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'confirming',
    });
    const outcome = processUserMessage(
      state,
      'change the budget to 2 lakh rupees'
    );

    expect(outcome.collectionStatus).toBe('confirming');
    expect(outcome.research).toBeNull();
    expect(outcome.profile.budget.value).toMatchObject({
      amount: 200_000,
      currency: 'INR',
    });
    expect(outcome.reply).toContain('₹2,00,000');
  });

  it('treats a confirmation that also changes a detail as a change', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'confirming',
    });
    const outcome = processUserMessage(state, 'yes, make it 7 days');

    expect(outcome.research).toBeNull();
    expect(outcome.collectionStatus).toBe('confirming');
    expect(outcome.profile.duration.value).toBe('7 days');
  });

  it('processes a repeated confirmation only once', () => {
    const first = processUserMessage(
      baseState({
        profile: completeProfile(),
        collectionStatus: 'confirming',
      }),
      'yes'
    );

    expect(first.research).not.toBeNull();

    const second = processUserMessage(
      baseState({
        profile: first.profile,
        collectionStatus: first.collectionStatus,
      }),
      'yes'
    );

    expect(second.research).toBeNull();
    expect(second.collectionStatus).toBe('researching');
  });

  it('ignores requirement changes while research is running', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'researching',
    });
    const outcome = processUserMessage(state, 'make it 10 days');

    expect(outcome.collectionStatus).toBe('researching');
    expect(outcome.research).toBeNull();
    expect(outcome.updates).toEqual({});
    expect(outcome.profile.duration.value).toBe('5 days');
  });
});

describe('post-research conversation', () => {
  it('does not restart research when the user says no', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'research-completed',
    });
    const outcome = processUserMessage(state, 'no');

    expect(outcome.collectionStatus).toBe('research-completed');
    expect(outcome.research).toBeNull();
  });

  it('re-runs only the research affected by a change', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'research-completed',
    });
    const outcome = processUserMessage(state, 'make the budget 2 lakh rupees');

    expect(outcome.collectionStatus).toBe('researching');
    expect(outcome.research?.scope).toBe('partial');
    expect(outcome.research?.stages).toEqual([
      'accommodation-research',
      'budget-estimation',
      'synthesis',
    ]);
    expect(outcome.research?.stages).not.toContain('destination-research');
  });

  it('asks what to change when the response is ambiguous', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'research-completed',
    });
    const outcome = processUserMessage(state, 'hmm');

    expect(outcome.collectionStatus).toBe('research-completed');
    expect(outcome.research).toBeNull();
    expect(outcome.reply.toLowerCase()).toContain('what would you like to change');
  });

  it('retries research only when the user asks after a failure', () => {
    const state = baseState({
      profile: completeProfile(),
      collectionStatus: 'research-failed',
      lastResearchScope: ['budget-estimation', 'synthesis'],
    });
    const outcome = processUserMessage(state, 'yes, try again');

    expect(outcome.collectionStatus).toBe('researching');
    expect(outcome.research).toEqual({
      scope: 'partial',
      stages: ['budget-estimation', 'synthesis'],
    });
  });
});

describe('state transitions', () => {
  it('moves from collection to review to research without skipping steps', () => {
    let state = baseState();

    const destination = processUserMessage(state, 'Japan');
    expect(destination.profile.destination.value).toBe('Japan');
    expect(destination.currentQuestion?.field).toBe('duration');
    state = nextState(state, destination);

    const duration = processUserMessage(state, '5 days');
    expect(duration.profile.duration.value).toBe('5 days');
    expect(duration.currentQuestion?.field).toBe('travelDates');
    state = nextState(state, duration);

    const dates = processUserMessage(state, 'in March');
    expect(dates.profile.travelDates.value).toBe('March');
    expect(dates.currentQuestion?.field).toBe('travellers');
    state = nextState(state, dates);

    const travellers = processUserMessage(state, 'solo');
    expect(travellers.profile.travellers.value).toBe(1);
    expect(travellers.currentQuestion).toBeNull();
    expect(travellers.collectionStatus).toBe('confirming');
    expect(travellers.research).toBeNull();
    state = nextState(state, travellers);

    const review = processUserMessage(state, 'my budget is 1 lakh rupees');
    expect(review.collectionStatus).toBe('confirming');
    expect(review.research).toBeNull();
    state = nextState(state, review);

    const confirm = processUserMessage(state, 'yes');
    expect(confirm.collectionStatus).toBe('researching');
    expect(confirm.research?.scope).toBe('full');
  });
});
