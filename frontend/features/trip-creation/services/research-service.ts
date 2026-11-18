import type {
  TripProfile,
  TripProfileFieldName,
} from '@/features/trip-creation/types';
import type {
  ResearchEvent,
  ResearchRun,
  ResearchStage,
  ResearchStageName,
  ResearchState,
  ResearchStatus,
  ResearchTool,
} from '@/features/trip-creation/types/research';
import { RESEARCH_STAGES, completedResearchProgress } from '@/features/trip-creation/types/research';
import type {
  ResearchAttraction,
  ResearchResult,
  ResearchSource,
} from '@/features/trip-creation/types/trip-profile';
import { formatBudget } from './conversation-engine';

const SIMULATED_STEP_DELAY_MS = 400;

const STAGE_TOOLS: Partial<Record<ResearchStageName, string[]>> = {
  'validate-requirements': ['validate_profile'],
  'destination-research': ['search_destination', 'fetch_climate'],
  'attractions-discovery': ['search_attractions', 'filter_by_interests'],
  'transportation-research': ['search_flights', 'search_local_transport'],
  'accommodation-research': ['search_accommodation', 'compare_areas'],
  'budget-estimation': [
    'estimate_flights',
    'estimate_accommodation',
    'estimate_daily',
  ],
  'practical-info-research': ['check_visa_requirements', 'fetch_local_customs'],
  synthesis: ['compile_proposal'],
};

const STAGE_SUMMARIES: Record<ResearchStageName, string> = {
  'validate-requirements': 'Trip preferences confirmed.',
  'destination-research': 'Destination information gathered.',
  'attractions-discovery': 'Attractions matched to your interests.',
  'transportation-research': 'Transportation options reviewed.',
  'accommodation-research': 'Accommodation areas reviewed.',
  'budget-estimation': 'Cost estimates prepared.',
  'practical-info-research': 'Practical travel information collected.',
  synthesis: 'Recommendations prepared.',
};

const STAGE_LABELS: Record<ResearchStageName, string> = {
  'validate-requirements': 'Understanding trip preferences',
  'destination-research': 'Researching destinations and attractions',
  'attractions-discovery': 'Researching destinations and attractions',
  'transportation-research': 'Evaluating transportation and accommodation',
  'accommodation-research': 'Evaluating transportation and accommodation',
  'budget-estimation': 'Estimating travel expenses',
  'practical-info-research': 'Gathering practical travel information',
  synthesis: 'Preparing personalized recommendations',
};

const INTEREST_ATTRACTIONS: Record<string, ResearchAttraction[]> = {
  Culture: [
    {
      name: 'Historic old town',
      description: 'Heritage streets, local traditions and landmark buildings.',
      category: 'Culture',
    },
  ],
  History: [
    {
      name: 'Heritage landmarks',
      description: 'Important historical sites and monuments worth a guided visit.',
      category: 'History',
    },
  ],
  'Local food': [
    {
      name: 'Local food market',
      description: 'Street food stalls and regional dishes in a lively market.',
      category: 'Local food',
    },
  ],
  Nature: [
    {
      name: 'Scenic nature spots',
      description: 'Parks, trails and viewpoints within easy reach of the city.',
      category: 'Nature',
    },
  ],
  Beaches: [
    {
      name: 'Best local beaches',
      description: 'Relaxed coastal spots with good swimming and sunset views.',
      category: 'Beaches',
    },
  ],
  Mountains: [
    {
      name: 'Mountain viewpoints',
      description: 'Day trips to elevated lookouts and hiking routes.',
      category: 'Mountains',
    },
  ],
  Museums: [
    {
      name: 'Museum district',
      description: 'Art, history and design collections in a walkable cluster.',
      category: 'Museums',
    },
  ],
  Temples: [
    {
      name: 'Temples and shrines',
      description: 'Quiet spiritual sites and gardens away from the busiest areas.',
      category: 'Temples',
    },
  ],
  Shopping: [
    {
      name: 'Local markets and shopping streets',
      description: 'Independent shops, craft stalls and well-known retail streets.',
      category: 'Shopping',
    },
  ],
  Nightlife: [
    {
      name: 'Evening entertainment district',
      description: 'Bars, live music and late-night dining options.',
      category: 'Nightlife',
    },
  ],
  Architecture: [
    {
      name: 'Architecture walk',
      description: 'A self-guided route through the city’s most distinctive buildings.',
      category: 'Architecture',
    },
  ],
  Adventure: [
    {
      name: 'Outdoor adventure day',
      description: 'Active experiences such as kayaking, cycling or guided hikes.',
      category: 'Adventure',
    },
  ],
  Hiking: [
    {
      name: 'Day hike',
      description: 'A well-marked trail with rewarding views and easy access.',
      category: 'Hiking',
    },
  ],
  Wildlife: [
    {
      name: 'Wildlife experience',
      description: 'Responsible wildlife viewing or a nearby nature reserve.',
      category: 'Wildlife',
    },
  ],
  Photography: [
    {
      name: 'Photography viewpoints',
      description: 'The most photogenic spots at sunrise and golden hour.',
      category: 'Photography',
    },
  ],
  Art: [
    {
      name: 'Art galleries',
      description: 'Contemporary and local art spaces in the cultural quarter.',
      category: 'Art',
    },
  ],
  Music: [
    {
      name: 'Live music venue',
      description: 'Local performers and an evening of regional music.',
      category: 'Music',
    },
  ],
  Scenery: [
    {
      name: 'Scenic overlook',
      description: 'A short trip for wide views across the surrounding landscape.',
      category: 'Scenery',
    },
  ],
};

const FALLBACK_ATTRACTIONS: ResearchAttraction[] = [
  {
    name: 'Historic centre',
    description: 'The walkable heart of the destination with local character.',
    category: 'Culture',
  },
  {
    name: 'Signature local experiences',
    description: 'A short list of experiences that define the destination.',
    category: 'Highlights',
  },
  {
    name: 'Local food market',
    description: 'A relaxed stop for regional dishes and everyday local life.',
    category: 'Local food',
  },
];

export interface ResearchRunOptions {
  stages?: ResearchStageName[];
  onEvent?: (event: ResearchEvent) => void;
  /** Test hook for deterministic runs. Defaults to the simulated step delay. */
  stepDelayMs?: number;
}

export interface ResearchRunOutcome {
  state: ResearchState;
  error: string | null;
}

function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function buildSources(destination: string): ResearchSource[] {
  const place = destination || 'your destination';
  const slug = slugify(destination) || 'destination';
  return [
    {
      title: `${place} travel guide`,
      url: `https://example.com/guides/${slug}`,
      snippet: `Practical overview of ${place}, including when to visit and what to see.`,
    },
    {
      title: `Getting around ${place}`,
      url: `https://example.com/transport/${slug}`,
      snippet: `Transport passes, local connections and useful routes around ${place}.`,
    },
    {
      title: `Where to stay in ${place}`,
      url: `https://example.com/stay/${slug}`,
      snippet: `Neighbourhood guide for choosing where to stay in ${place}.`,
    },
  ];
}

export class ResearchService {
  private controller: AbortController | null = null;

  abort() {
    this.controller?.abort();
    this.controller = null;
  }

  async validateRequirements(profile: TripProfile): Promise<{
    valid: boolean;
    missing: TripProfileFieldName[];
  }> {
    const missing: TripProfileFieldName[] = [];
    const core: TripProfileFieldName[] = [
      'destination',
      'duration',
      'travelDates',
      'travellers',
    ];

    for (const name of core) {
      const field = profile[name];
      if (field.status !== 'known' || field.value == null) {
        missing.push(name);
      }
    }

    if (
      !missing.includes('travellers') &&
      (profile.travellers.value == null || profile.travellers.value <= 0)
    ) {
      missing.push('travellers');
    }

    return { valid: missing.length === 0, missing };
  }

  async startResearch(
    profile: TripProfile,
    options: ResearchRunOptions = {}
  ): Promise<ResearchRunOutcome> {
    this.abort();
    this.controller = new AbortController();

    const validation = await this.validateRequirements(profile);
    if (!validation.valid) {
      return {
        state: {
          ...this.buildInitialState(),
          status: 'failed',
          error: 'Some trip details are still missing.',
        },
        error: 'Some trip details are still missing.',
      };
    }

    const state = this.buildInitialState();
    state.status = 'running';
    state.startedAt = new Date();

    const scope = options.stages ?? RESEARCH_STAGES;
    const onEvent = options.onEvent;
    const stepDelayMs = options.stepDelayMs ?? SIMULATED_STEP_DELAY_MS;

    try {
      for (const stageName of RESEARCH_STAGES) {
        if (this.controller.signal.aborted) {
          break;
        }

        if (!scope.includes(stageName)) {
          this.markStagePreserved(state, stageName);
          onEvent?.({
            type: 'stage_completed',
            stage: stageName,
            summary: 'Using findings from earlier research.',
            error: null,
            timestamp: new Date(),
          });
          continue;
        }

        await this.runStage(state, stageName, onEvent, stepDelayMs);
        state.currentStage = null;
        state.overallProgress = completedResearchProgress(state);
      }

      if (this.controller.signal.aborted) {
        return {
          state: {
            ...state,
            status: 'failed',
            error: 'Research was interrupted.',
            completedAt: new Date(),
          },
          error: 'Research was interrupted.',
        };
      }

      state.status = 'completed';
      state.completedAt = new Date();
      state.findings = 'Research complete. Your recommendations are ready.';
      return { state, error: null };
    } catch {
      state.status = 'failed';
      state.error = 'Research could not be completed.';
      state.completedAt = new Date();
      return { state, error: state.error };
    }
  }

  getResearchResults(
    state: ResearchState,
    profile: TripProfile
  ): ResearchResult {
    const attractions: ResearchAttraction[] = [];

    const destination = profile.destination.value ?? '';
    const duration = profile.duration.value ?? '';
    const departure = profile.departureLocation.value;
    const interests = profile.interests.value ?? [];
    const budget = profile.budget.value;
    const accommodation = profile.accommodationPreference.value;

    const overviewParts: string[] = [];
    if (destination) {
      overviewParts.push(
        `${destination} is a strong fit for a ${duration ? duration.toLowerCase() : 'flexible'} trip.`
      );
    }
    if (interests.length > 0) {
      overviewParts.push(
        `Your interests in ${interests.map((interest) => interest.toLowerCase()).join(', ')} shaped the suggestions below.`
      );
    }

    if (
      state.stages.some(
        (stage) => stage.name === 'attractions-discovery' && stage.status === 'completed'
      )
    ) {
      const seen = new Set<string>();
      const candidates =
        interests.length > 0
          ? interests.flatMap((interest) => INTEREST_ATTRACTIONS[interest] ?? [])
          : FALLBACK_ATTRACTIONS;

      for (const attraction of [...candidates, ...FALLBACK_ATTRACTIONS]) {
        if (attractions.length >= 6) {
          break;
        }
        if (!seen.has(attraction.name)) {
          seen.add(attraction.name);
          attractions.push(attraction);
        }
      }
    }

    const transportation = state.stages.some(
      (stage) =>
        stage.name === 'transportation-research' && stage.status === 'completed'
    )
      ? departure
        ? `Flights from ${departure} into ${destination || 'the destination'}, plus local trains, buses and walking routes for getting around.`
        : `Local trains, buses and walking routes make it easy to get around ${destination || 'the destination'}.`
      : null;

    const accommodationInfo = state.stages.some(
      (stage) =>
        stage.name === 'accommodation-research' && stage.status === 'completed'
    )
      ? `${accommodation ?? 'Central'} stays work well as a base, with easy access to the main sights and transport.`
      : null;

    const practicalInfo = state.stages.some(
      (stage) =>
        stage.name === 'practical-info-research' && stage.status === 'completed'
    )
      ? 'Check visa and entry requirements for your nationality before booking. Peak seasons are busiest, so book transport and accommodation early.'
      : null;

    const budgetEstimate = budget
      ? `Estimated ${formatBudget(budget)} for ${profile.travellers.value ?? 1} traveller${profile.travellers.value === 1 ? '' : 's'}, covering transport, accommodation, food and activities.`
      : null;

    const completedStages = new Set(
      state.stages
        .filter((stage) => stage.status === 'completed')
        .map((stage) => stage.name)
    );
    const sources: ResearchSource[] = buildSources(destination).filter(
      (_source, index) => {
        if (index === 0) {
          return completedStages.has('destination-research');
        }
        if (index === 1) {
          return completedStages.has('transportation-research');
        }
        return completedStages.has('accommodation-research');
      }
    );

    return {
      destinationOverview:
        overviewParts.length > 0 ? overviewParts.join(' ') : null,
      attractions,
      transportation,
      accommodation: accommodationInfo,
      practicalInfo,
      budgetEstimate,
      sources,
    };
  }

  private buildInitialState(): ResearchState {
    return {
      status: 'pending',
      currentStage: null,
      stages: RESEARCH_STAGES.map((name) => ({
        name,
        label: STAGE_LABELS[name],
        status: 'pending',
        progress: 0,
        tools: [],
        sources: [],
        summary: null,
        error: null,
        startedAt: null,
        completedAt: null,
      })),
      overallProgress: 0,
      sources: [],
      findings: null,
      error: null,
      startedAt: null,
      completedAt: null,
    };
  }

  private markStagePreserved(state: ResearchState, stageName: ResearchStageName) {
    const stage = state.stages.find((item) => item.name === stageName);
    if (!stage) {
      return;
    }
    stage.status = 'completed';
    stage.progress = 100;
    stage.summary = 'Using findings from earlier research.';
    stage.completedAt = new Date();
  }

  private async runStage(
    state: ResearchState,
    stageName: ResearchStageName,
    onEvent: ((event: ResearchEvent) => void) | undefined,
    stepDelayMs: number
  ): Promise<void> {
    const stageStart = new Date();
    const stage = state.stages.find((item) => item.name === stageName);
    state.currentStage = stageName;
    if (stage) {
      stage.status = 'running';
      stage.startedAt = stageStart;
      stage.progress = 10;
    }

    onEvent?.({
      type: 'stage_started',
      stage: stageName,
      error: null,
      summary: null,
      timestamp: stageStart,
    });

    const tools = STAGE_TOOLS[stageName] ?? [];
    const stageTools: ResearchTool[] = [];

    for (const toolName of tools) {
      if (this.controller?.signal.aborted) {
        return;
      }

      const tool: ResearchTool = {
        name: toolName,
        input: {},
        output: null,
        status: 'running',
        startedAt: new Date(),
        completedAt: null,
        error: null,
      };
      stageTools.push(tool);

      await this.simulateStep(stepDelayMs);
      tool.status = 'completed';
      tool.completedAt = new Date();
      tool.output = { simulated: true };
    }

    if (stage) {
      stage.status = 'completed';
      stage.progress = 100;
      stage.tools = stageTools;
      stage.summary = STAGE_SUMMARIES[stageName];
      stage.completedAt = new Date();
    }

    onEvent?.({
      type: 'stage_completed',
      stage: stageName,
      summary: STAGE_SUMMARIES[stageName],
      error: null,
      timestamp: new Date(),
    });
  }

  private async simulateStep(delayMs: number): Promise<void> {
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(resolve, delayMs);
      this.controller?.signal.addEventListener(
        'abort',
        () => {
          clearTimeout(timeout);
          reject(new Error('Aborted'));
        },
        { once: true }
      );
    });
  }
}

export const researchService = new ResearchService();

function valuesEqual(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * Works out which pipeline stages a requirement change invalidates. Unchanged
 * research is preserved instead of re-running the whole pipeline.
 */
export function determineAffectedStages(
  previous: TripProfile,
  next: TripProfile
): ResearchStageName[] {
  const changed = (name: TripProfileFieldName) =>
    !valuesEqual(previous[name].value, next[name].value);

  if (changed('destination')) {
    return [...RESEARCH_STAGES];
  }

  const stages = new Set<ResearchStageName>();

  if (
    changed('interests') ||
    changed('travelStyle') ||
    changed('specialRequirements')
  ) {
    stages.add('attractions-discovery');
  }
  if (changed('departureLocation') || changed('travellers')) {
    stages.add('transportation-research');
  }
  if (
    changed('accommodationPreference') ||
    changed('travellers') ||
    changed('budget') ||
    changed('specialRequirements')
  ) {
    stages.add('accommodation-research');
  }
  if (
    changed('budget') ||
    changed('duration') ||
    changed('travellers') ||
    changed('departureLocation')
  ) {
    stages.add('budget-estimation');
  }
  if (changed('travelDates') || changed('duration')) {
    stages.add('practical-info-research');
  }

  if (stages.size > 0) {
    stages.add('synthesis');
  }

  return RESEARCH_STAGES.filter((name) => stages.has(name));
}

/**
 * Keeps earlier findings for sections that were not part of a partial run.
 */
export function mergeResearchResults(
  previous: ResearchResult,
  next: ResearchResult,
  scope: ResearchStageName[]
): ResearchResult {
  const affected = new Set(scope);
  const destinationChanged =
    affected.has('destination-research') ||
    affected.has('attractions-discovery');

  return {
    destinationOverview: destinationChanged
      ? next.destinationOverview
      : previous.destinationOverview,
    attractions: destinationChanged ? next.attractions : previous.attractions,
    transportation: affected.has('transportation-research')
      ? next.transportation
      : previous.transportation,
    accommodation: affected.has('accommodation-research')
      ? next.accommodation
      : previous.accommodation,
    practicalInfo: affected.has('practical-info-research')
      ? next.practicalInfo
      : previous.practicalInfo,
    budgetEstimate: affected.has('budget-estimation')
      ? next.budgetEstimate
      : previous.budgetEstimate,
    sources: destinationChanged
      ? next.sources
      : [...previous.sources, ...next.sources].filter(
          (source, index, list) =>
            list.findIndex((item) => item.url === source.url) === index
        ),
  };
}

/**
 * Applies a research event to a run without duplicating stages or messages.
 */
export function applyResearchEvent(
  run: ResearchRun,
  event: ResearchEvent
): ResearchRun {
  if (
    event.type === 'stage_started' ||
    event.type === 'stage_completed' ||
    event.type === 'stage_failed'
  ) {
    // A late or repeated start event must not undo completed work.
    const target = run.stages.find((stage) => stage.name === event.stage);
    if (event.type === 'stage_started' && target?.status === 'completed') {
      return run;
    }

    const status: ResearchStatus =
      event.type === 'stage_started'
        ? 'running'
        : event.type === 'stage_completed'
          ? 'completed'
          : 'failed';

    const stages = run.stages.map((stage) =>
      stage.name === event.stage
        ? {
            ...stage,
            status,
            progress: status === 'completed' ? 100 : stage.progress,
            summary: event.summary ?? stage.summary,
            error: event.type === 'stage_failed' ? event.error : stage.error,
            startedAt:
              event.type === 'stage_started' ? new Date() : stage.startedAt,
            completedAt:
              event.type === 'stage_completed' || event.type === 'stage_failed'
                ? new Date()
                : stage.completedAt,
          }
        : stage
    );

    return {
      ...run,
      stages,
      status:
        event.type === 'stage_failed'
          ? 'failed'
          : event.type === 'stage_started'
            ? 'running'
            : run.status,
    };
  }

  if (event.type === 'source_added' && event.source) {
    const source = event.source;
    const stages = run.stages.map((stage) =>
      stage.name === event.stage
        ? {
            ...stage,
            sources: stage.sources.some((item) => item.url === source.url)
              ? stage.sources
              : [...stage.sources, source],
          }
        : stage
    );
    return { ...run, stages };
  }

  return run;
}

export function buildInitialStages(): ResearchStage[] {
  return RESEARCH_STAGES.map((name) => ({
    name,
    label: STAGE_LABELS[name],
    status: 'pending',
    progress: 0,
    tools: [],
    sources: [],
    summary: null,
    error: null,
    startedAt: null,
    completedAt: null,
  }));
}
