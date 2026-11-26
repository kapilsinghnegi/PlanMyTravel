import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { AssistantChat } from '../assistant-chat';
import { apiRequirementsToProfile } from '../../services/trip-mapping';
import type { ApiRequirements } from '../../types/api';

const requirements: ApiRequirements = {
  destination: 'Jaipur',
  duration_days: 4,
  travel_dates: {
    precision: 'month',
    start_date: null,
    end_date: null,
    month: 12,
    year: 2026,
    description: null,
  },
  departure_location: 'Delhi',
  travellers: 2,
  budget: { amount: 50000, currency: 'INR', basis: 'total' },
  interests: null,
  travel_style: null,
  accommodation_preference: null,
  special_requirements: null,
};

describe('AssistantChat with official AI Elements Suggestion strip', () => {
  it('renders official Suggestions strip with post-research prompts above free-text input', () => {
    const html = renderToStaticMarkup(
      React.createElement(AssistantChat, {
        messages: [
          {
            id: 'm1',
            role: 'assistant',
            content: 'Your research for Jaipur is ready.',
            createdAt: new Date(),
          },
        ],
        isSending: false,
        inputValue: '',
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        currentQuestion: null,
        onQuickReply: vi.fn(),
        collectionStatus: 'confirmed',
        profile: apiRequirementsToProfile(requirements, 'ready_for_research'),
        error: null,
        aiNotice: null,
        research: {
          job: {
            id: 'job-1',
            tripId: 'trip-1',
            status: 'completed',
            runType: 'full',
            createdAt: '2026-12-02T10:00:00Z',
            updatedAt: '2026-12-02T10:01:00Z',
          },
          result: {
            schemaVersion: '2.0',
            destination: 'Jaipur',
            overview: 'Pink City',
            highlights: [],
            insights: [],
            attractions: [],
            localExperiences: [],
            restaurants: [],
            dayTrips: [],
            transportation: {
              overview: 'Trains and flights available.',
              options: [],
              routes: [],
              transfers: [],
            },
            accommodation: {
              overview: 'Hotels across budgets.',
              areas: [],
              hotels: [],
            },
            practicalInfo: {
              visa: null,
              safety: null,
              health: null,
              money: null,
              connectivity: null,
              localCustoms: null,
              bestTimeToVisit: 'October to March',
              packing: null,
              sourceIds: [],
            },
            budget: {
              currency: 'INR',
              totalEstimate: 45000,
              perPersonEstimate: 22500,
              statedBudget: { amount: 50000, currency: 'INR', basis: 'total' },
              withinBudget: true,
              completenessStatus: 'complete',
              breakdown: [],
              notes: [],
            },
            sources: [],
            categoryStatuses: [],
            synthesisStatus: 'complete',
            completenessStatus: 'complete',
            researchNotes: [],
            lastResearchedAt: '2026-12-02T10:01:00Z',
            pricingDisclaimer: 'Estimates only.',
          },
        },
      })
    );

    expect(html).toContain('data-slot="suggestions"');
    expect(html).toContain('data-slot="suggestion"');
    expect(html).toContain('Prefer quieter attractions');
    expect(html).toContain('Keep the itinerary relaxed');
    expect(html).toContain('Find cheaper accommodation');
    expect(html).toContain('Type your message');
  });
});
