import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { TripContextPanel } from '../trip-context-panel';
import { AttractionReviewCard } from '../attraction-review-card';
import type { TripProfile } from '@/features/trip-creation/types';

function field<T>(value: T | null, status: 'known' | 'unknown' = 'known') {
  return {
    value,
    status,
    source: status === 'known' ? ('user' as const) : null,
    updatedAt: new Date('2026-11-26T00:00:00Z'),
  };
}

function mockProfile(): TripProfile {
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
  };
}

describe('TripContextPanel & AttractionReviewCard', () => {
  it('renders both Save and Cancel buttons while editing a field', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripContextPanel, {
        profile: mockProfile(),
        initialPrompt: 'Plan a 3 day trip to Jaipur',
        onClose: vi.fn(),
        onUpdate: vi.fn(),
        editField: 'destination',
        setEditField: vi.fn(),
      })
    );

    expect(html).toContain('aria-label="Save destination"');
    expect(html).toContain('aria-label="Cancel editing destination"');
  });

  it('uses container-query responsive grid and wrapped action bars inside AttractionReviewCard', () => {
    const html = renderToStaticMarkup(
      React.createElement(AttractionReviewCard, {
        shortlist: [
          {
            id: 'a1',
            name: 'Amber Fort',
            category: 'Historical Monument',
            description: 'Hilltop fort.',
            selectionState: 'recommended',
            matchReasons: ['Major attraction from destination research'],
          },
        ],
        destination: 'Jaipur',
        isSubmitting: false,
        onSubmit: vi.fn(),
      })
    );

    expect(html).toContain('@container');
    expect(html).toContain('@md:grid-cols-2');
    expect(html).toContain('flex-wrap');
  });
});
