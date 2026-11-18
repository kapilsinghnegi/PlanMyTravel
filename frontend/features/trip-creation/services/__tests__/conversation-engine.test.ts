import { describe, expect, it } from 'vitest';

import {
  applyUpdates,
  buildReviewMessage,
  detectUserIntent,
  extractFromMessage,
  formatBudget,
  parseBudgetValue,
} from '../conversation-engine';
import { emptyProfile } from '../../types';
import type { BudgetValue } from '../../types';

function extract(text: string, expectedField?: Parameters<typeof extractFromMessage>[2]) {
  const profile = emptyProfile();
  return applyUpdates(profile, extractFromMessage(text, profile, expectedField));
}

describe('requirement extraction', () => {
  it('separates destination, departure, duration, travellers and budget', () => {
    const profile = extract(
      '5-day solo trip to Japan from India under 1 lakh rupees'
    );

    expect(profile.destination.value).toBe('Japan');
    expect(profile.departureLocation.value).toBe('India');
    expect(profile.duration.value).toBe('5 days');
    expect(profile.travellers.value).toBe(1);
    expect(profile.budget.value).toEqual({
      amount: 100_000,
      currency: 'INR',
      scope: 'total',
    });
  });

  it('keeps ₹1 lakh as INR 100,000 instead of USD 5', () => {
    const profile = extract('A 5-day trip to Japan with a budget of ₹1 lakh');

    expect(profile.budget.value).toEqual({
      amount: 100_000,
      currency: 'INR',
      scope: 'total',
    });
  });

  it('preserves the existing currency when only the amount changes', () => {
    const base = extract('Japan trip with a budget of 1 lakh rupees');
    const updated = applyUpdates(
      base,
      extractFromMessage('make it 1.5 lakh', base)
    );

    expect(updated.budget.value).toEqual({
      amount: 150_000,
      currency: 'INR',
      scope: 'total',
    });
  });

  it('does not treat a duration as the budget', () => {
    const profile = extract('5 days in Japan, spending around 80000 rupees');

    expect(profile.duration.value).toBe('5 days');
    expect((profile.budget.value as BudgetValue).amount).toBe(80_000);
  });

  it('stores interests separately from destination and departure', () => {
    const profile = extract(
      'I love culture and local food, and I am flying from Delhi to Japan'
    );

    expect(profile.destination.value).toBe('Japan');
    expect(profile.departureLocation.value).toBe('Delhi');
    expect(profile.interests.value).toEqual(
      expect.arrayContaining(['Culture', 'Local food'])
    );
  });

  it('accepts a short destination answer', () => {
    const profile = extract('japan', 'destination');
    expect(profile.destination.value).toBe('Japan');
  });

  it('finds the destination after filler words', () => {
    expect(extract('I want to go to Japan').destination.value).toBe('Japan');
    expect(extract('flying from Delhi to Japan').destination.value).toBe(
      'Japan'
    );
  });

  it('does not invent a destination from a discovery request', () => {
    const profile = extract('suggest somewhere warm for a week');
    expect(profile.destination.value).toBeNull();
  });

  it('handles approximate dates without inventing exact ones', () => {
    expect(extract('next month would be ideal').travelDates.value).toBe(
      'Next month'
    );
    expect(extract('sometime in late March 2027').travelDates.value).toBe(
      'Late March 2027'
    );
    expect(extract('my dates are flexible').travelDates.value).toBe(
      'Flexible'
    );
  });

  it('does not read a modal "may" as the month of May', () => {
    const profile = extract('I may go in March');
    expect(profile.travelDates.value).toBe('March');
  });

  it('does not overwrite existing requirements when one field changes', () => {
    const base = extract('5-day solo trip to Japan in March under 1 lakh rupees');
    const updated = applyUpdates(
      base,
      extractFromMessage('actually make it 7 days', base)
    );

    expect(updated.duration.value).toBe('7 days');
    expect(updated.destination.value).toBe('Japan');
    expect(updated.travelDates.value).toBe('March');
    expect(updated.budget.value).toEqual({
      amount: 100_000,
      currency: 'INR',
      scope: 'total',
    });
  });
});

describe('intent detection', () => {
  it('recognises explicit confirmation', () => {
    expect(detectUserIntent('yes, go ahead')).toBe('confirm');
    expect(detectUserIntent('looks good')).toBe('confirm');
    expect(detectUserIntent('confirm')).toBe('confirm');
  });

  it('recognises rejection without starting research', () => {
    expect(detectUserIntent('no')).toBe('reject');
    expect(detectUserIntent('not yet')).toBe('reject');
    expect(detectUserIntent('no changes')).toBe('reject');
  });

  it('recognises change requests', () => {
    expect(detectUserIntent('make it 7 days')).toBe('change');
    expect(detectUserIntent('can we change the budget')).toBe('change');
  });
});

describe('budget helpers', () => {
  it('formats INR without losing the currency', () => {
    const text = formatBudget({
      amount: 100_000,
      currency: 'INR',
      scope: 'total',
    });
    expect(text).toContain('₹');
    expect(text).toContain('1,00,000');
    expect(text).toContain('total');
  });

  it('parses a budget edited in the Trip Details panel', () => {
    expect(parseBudgetValue('₹1,50,000 total')).toEqual({
      amount: 150_000,
      currency: 'INR',
      scope: 'total',
    });
  });
});

describe('review summary', () => {
  it('includes the trip details and asks for confirmation', () => {
    const profile = extract(
      '5-day solo trip to Japan from India in March under 1 lakh rupees'
    );
    const summary = buildReviewMessage(profile);

    expect(summary).toContain('Destination: Japan');
    expect(summary).toContain('Departing from: India');
    expect(summary).toContain('Duration: 5 days');
    expect(summary).toContain('₹1,00,000');
    expect(summary.toLowerCase()).toContain('reply "yes"');
  });
});
