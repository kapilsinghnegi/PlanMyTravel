import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { ItineraryProposalCard } from '../itinerary-proposal-card';
import type { ItineraryEditProposal } from '@/features/trip-creation/types/itinerary';

function makeProposal(
  overrides: Partial<ItineraryEditProposal> = {}
): ItineraryEditProposal {
  return {
    id: 'prop-1',
    tripId: 'trip-1',
    baseItineraryId: 'itin-1',
    baseVersionNumber: 1,
    status: 'pending',
    userRequest: 'Add TeamLab Planets on Day 1 afternoon and update dinner',
    operations: [
      {
        operation_type: 'ADD_ACTIVITY',
        day_number: 1,
        title: 'TeamLab Planets TOKYO',
        start_time: '14:30',
        end_time: '16:30',
        cost_amount: 32,
        currency: 'USD',
      },
    ],
    affectedDays: [1],
    explanation: 'Added TeamLab Planets to Day 1 afternoon with travel buffer.',
    previewDiff: {
      items: [
        {
          change_type: 'added',
          day_number: 1,
          title: 'TeamLab Planets TOKYO',
          after_timing: '14:30 - 16:30',
          after_location: 'Toyosu',
          after_cost: 32,
          currency: 'USD',
          changed_fields: ['title', 'start_time', 'end_time'],
          protected_fields_preserved: [],
        },
        {
          change_type: 'modified',
          day_number: 1,
          title: 'Sushi Lunch',
          before_timing: '12:00 - 13:00',
          after_timing: '12:00 - 13:00',
          changed_fields: ['description'],
          protected_fields_preserved: ['start_time'],
        },
      ],
      day_changes: [],
      metadata_changes: [],
    },
    budgetImpact: {
      before_total: 100,
      after_total: 132,
      delta: 32,
      currency: 'USD',
      budget_limit: 500,
      within_budget_before: true,
      within_budget_after: true,
      completeness_status: 'partial',
    },
    travelTimeImpact: {
      before_total_minutes: 25,
      after_total_minutes: 40,
      delta_minutes: 15,
      affected_days: [1],
    },
    validationResults: {
      is_valid: true,
      warnings: ['Tighter transition before evening dinner.'],
      errors: [],
      feasibility_score_before: 92,
      feasibility_score_after: 88,
    },
    manualConflicts: [
      {
        activity_id: 'act-1',
        activity_title: 'Sushi Lunch',
        day_number: 1,
        conflicting_fields: ['start_time'],
        field_conflicts: [
          {
            conflict_key: 'act-1:start_time',
            field: 'start_time',
            existing_value: '12:00',
            proposed_value: '11:30',
            resolution: 'preserve_manual',
          },
        ],
        resolution: 'preserved_manual_edit',
        message: 'Preserved manually edited start time (12:00 - 13:00).',
      },
    ],
    createdAt: '2026-11-26T00:00:00Z',
    updatedAt: '2026-11-26T00:00:00Z',
    ...overrides,
  };
}

describe('ItineraryProposalCard', () => {
  it('renders preview diff, manual conflict protection, budget/transit impacts, and approval buttons', () => {
    const html = renderToStaticMarkup(
      React.createElement(ItineraryProposalCard, {
        proposal: makeProposal(),
        activeVersionNumber: 1,
        onApprove: vi.fn(),
        onReject: vi.fn(),
        onRevise: vi.fn(),
      })
    );

    expect(html).toContain('Proposed Itinerary Changes');
    expect(html).toContain('TeamLab Planets TOKYO');
    expect(html).toContain('Manual edit conflicts');
    expect(html).toContain('Partial application');
    expect(html).toContain('Your manual value');
    expect(html).toContain('12:00');
    expect(html).toContain('AI proposed value');
    expect(html).toContain('11:30');
    expect(html).toContain('Keep manual');
    expect(html).toContain('Allow AI change');
    expect(html).toContain('Preserved manual edits: start_time');
    expect(html).toContain('+$32');
    expect(html).toContain('+15 min');
    expect(html).toContain('88/100');
    expect(html).toContain('Approve &amp; Apply');
    expect(html).toContain('Ask AI to Revise');
    expect(html).toContain('Reject');
  });

  it('flags stale proposals when active itinerary version advanced and hides Approve button', () => {
    const html = renderToStaticMarkup(
      React.createElement(ItineraryProposalCard, {
        proposal: makeProposal({ baseVersionNumber: 1, status: 'pending' }),
        activeVersionNumber: 2,
        onApprove: vi.fn(),
        onReject: vi.fn(),
        onRevise: vi.fn(),
      })
    );

    expect(html).toContain('Outdated');
    expect(html).toContain(
      'This proposal was generated against v1, but the current itinerary is now v2'
    );
    expect(html).not.toContain('Approve &amp; Apply');
    expect(html).toContain('Regenerate against Latest Version');
  });
});
