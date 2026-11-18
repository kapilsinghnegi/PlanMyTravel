import { describe, expect, it } from 'vitest';

import {
  applyResearchEvent,
  buildInitialStages,
  determineAffectedStages,
  mergeResearchResults,
  ResearchService,
} from '../research-service';
import type { ResearchEvent, ResearchRun } from '../../types/research';
import { RESEARCH_STAGES } from '../../types/research';
import { applyUpdates, extractFromMessage } from '../conversation-engine';
import { emptyProfile } from '../../types';
import type { ResearchResult } from '../../types/trip-profile';
import type { TripProfile } from '../../types';

function profileFrom(text: string): TripProfile {
  const profile = emptyProfile();
  return applyUpdates(profile, extractFromMessage(text, profile));
}

const PROMPT =
  '5-day solo trip to Japan from India in March under 1 lakh rupees with culture and local food';

function emptyResult(): ResearchResult {
  return {
    destinationOverview: null,
    attractions: [],
    transportation: null,
    accommodation: null,
    practicalInfo: null,
    budgetEstimate: null,
    sources: [],
  };
}

function makeRun(): ResearchRun {
  return {
    id: 'run-1',
    status: 'running',
    scope: [...RESEARCH_STAGES],
    stages: buildInitialStages(),
    afterMessageId: 'message-1',
    resultsMessageId: null,
    result: null,
    error: null,
    startedAt: new Date(),
    completedAt: null,
  };
}

describe('research run events', () => {
  it('emits one start and one completion per stage, without duplicates', async () => {
    const service = new ResearchService();
    const events: ResearchEvent[] = [];

    const { state, error } = await service.startResearch(profileFrom(PROMPT), {
      stepDelayMs: 0,
      onEvent: (event) => events.push(event),
    });

    expect(error).toBeNull();
    expect(state.status).toBe('completed');

    for (const stage of RESEARCH_STAGES) {
      const started = events.filter(
        (event) => event.type === 'stage_started' && event.stage === stage
      );
      const completed = events.filter(
        (event) => event.type === 'stage_completed' && event.stage === stage
      );
      expect(started).toHaveLength(1);
      expect(completed).toHaveLength(1);
    }
  });

  it('runs only the requested stages and preserves the rest', async () => {
    const service = new ResearchService();
    const scope = ['budget-estimation', 'synthesis'] as const;

    const { state } = await service.startResearch(profileFrom(PROMPT), {
      stages: [...scope],
      stepDelayMs: 0,
    });

    const ran = state.stages.filter((stage) =>
      (scope as readonly string[]).includes(stage.name)
    );
    const preserved = state.stages.filter(
      (stage) => !(scope as readonly string[]).includes(stage.name)
    );

    expect(ran.every((stage) => stage.status === 'completed')).toBe(true);
    expect(
      preserved.every((stage) => stage.summary === 'Using findings from earlier research.')
    ).toBe(true);
  });

  it('applies each event idempotently so a repeated event cannot duplicate work', () => {
    const started: ResearchEvent = {
      type: 'stage_started',
      stage: 'destination-research',
      summary: null,
      error: null,
      timestamp: new Date(),
    };
    const completed: ResearchEvent = {
      type: 'stage_completed',
      stage: 'destination-research',
      summary: 'Destination information gathered.',
      error: null,
      timestamp: new Date(),
    };

    const once = applyResearchEvent(applyResearchEvent(makeRun(), started), completed);
    const twice = applyResearchEvent(once, completed);
    const thrice = applyResearchEvent(twice, started);

    const destination = (run: ResearchRun) =>
      run.stages.filter((stage) => stage.name === 'destination-research');

    expect(destination(once)).toHaveLength(1);
    expect(destination(twice)).toHaveLength(1);
    expect(destination(twice)[0].status).toBe('completed');
    expect(destination(thrice)).toHaveLength(1);
    expect(thrice.stages).toHaveLength(RESEARCH_STAGES.length);
  });

  it('marks the run failed when a stage fails', () => {
    const run = applyResearchEvent(makeRun(), {
      type: 'stage_failed',
      stage: 'budget-estimation',
      summary: null,
      error: 'Pricing unavailable',
      timestamp: new Date(),
    });

    expect(run.status).toBe('failed');
    expect(run.stages.find((stage) => stage.name === 'budget-estimation')?.status).toBe(
      'failed'
    );
  });

  it('produces structured results instead of tool output', async () => {
    const profile = profileFrom(PROMPT);
    const service = new ResearchService();
    const { state } = await service.startResearch(profile, { stepDelayMs: 0 });

    const result = service.getResearchResults(state, profile);

    expect(result.destinationOverview).toContain('Japan');
    expect(result.attractions.length).toBeGreaterThan(0);
    expect(result.transportation).toContain('India');
    expect(result.accommodation).toBeTruthy();
    expect(result.practicalInfo).toBeTruthy();
    expect(result.budgetEstimate).toContain('₹1,00,000');
    expect(result.sources.length).toBeGreaterThan(0);
    expect(JSON.stringify(result)).not.toMatch(/search_attractions|estimate_daily/);
  });

  it('reports missing requirements instead of starting', async () => {
    const service = new ResearchService();
    const { state, error } = await service.startResearch(emptyProfile(), {
      stepDelayMs: 0,
    });

    expect(error).not.toBeNull();
    expect(state.status).toBe('failed');
  });
});

describe('partial research scope', () => {
  it('treats a destination change as a full re-run', () => {
    const previous = profileFrom(PROMPT);
    const next = applyUpdates(
      previous,
      extractFromMessage('actually make it Thailand', previous)
    );

    expect(determineAffectedStages(previous, next)).toEqual(RESEARCH_STAGES);
  });

  it('limits a budget change to the affected stages', () => {
    const previous = profileFrom(PROMPT);
    const next = applyUpdates(
      previous,
      extractFromMessage('make the budget 2 lakh rupees', previous)
    );

    expect(determineAffectedStages(previous, next)).toEqual([
      'accommodation-research',
      'budget-estimation',
      'synthesis',
    ]);
  });

  it('returns no stages when nothing meaningful changed', () => {
    const previous = profileFrom(PROMPT);
    const next = applyUpdates(
      previous,
      extractFromMessage('thanks', previous)
    );

    expect(determineAffectedStages(previous, next)).toEqual([]);
  });

  it('preserves previous findings outside the partial scope', () => {
    const previous: ResearchResult = {
      ...emptyResult(),
      destinationOverview: 'Old overview',
      attractions: [
        { name: 'Old attraction', description: 'Old', category: 'Culture' },
      ],
      transportation: 'Old transport',
      accommodation: 'Old stay',
      practicalInfo: 'Old practical',
      budgetEstimate: 'Old budget',
      sources: [
        { title: 'Old source', url: 'https://example.com/old', snippet: 'Old' },
      ],
    };
    const next: ResearchResult = {
      ...emptyResult(),
      destinationOverview: 'New overview',
      attractions: [
        { name: 'New attraction', description: 'New', category: 'Culture' },
      ],
      transportation: 'New transport',
      accommodation: 'New stay',
      practicalInfo: 'New practical',
      budgetEstimate: 'New budget',
      sources: [
        { title: 'New source', url: 'https://example.com/new', snippet: 'New' },
      ],
    };

    const merged = mergeResearchResults(previous, next, [
      'budget-estimation',
      'synthesis',
    ]);

    expect(merged.destinationOverview).toBe('Old overview');
    expect(merged.attractions).toEqual(previous.attractions);
    expect(merged.transportation).toBe('Old transport');
    expect(merged.accommodation).toBe('Old stay');
    expect(merged.practicalInfo).toBe('Old practical');
    expect(merged.budgetEstimate).toBe('New budget');
    expect(merged.sources.map((source) => source.url)).toEqual(
      expect.arrayContaining(['https://example.com/old', 'https://example.com/new'])
    );
  });
});
