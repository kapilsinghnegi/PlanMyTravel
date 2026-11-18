import type { ResearchResult } from './trip-profile';

export type ResearchStatus = 'pending' | 'running' | 'completed' | 'failed';

export type ResearchStageName =
  | 'validate-requirements'
  | 'destination-research'
  | 'attractions-discovery'
  | 'transportation-research'
  | 'accommodation-research'
  | 'budget-estimation'
  | 'practical-info-research'
  | 'synthesis';

export interface ResearchTool {
  name: string;
  input: Record<string, unknown>;
  output: unknown;
  status: ResearchStatus;
  startedAt: Date;
  completedAt: Date | null;
  error: string | null;
}

export interface ResearchSource {
  url: string;
  title: string;
  snippet: string;
  stage: ResearchStageName;
}

export interface ResearchStage {
  name: ResearchStageName;
  label: string;
  status: ResearchStatus;
  progress: number; // 0-100
  tools: ResearchTool[];
  sources: ResearchSource[];
  summary: string | null;
  error: string | null;
  startedAt: Date | null;
  completedAt: Date | null;
}

export interface ResearchEvent {
  type:
    | 'stage_started'
    | 'stage_progress'
    | 'stage_completed'
    | 'stage_failed'
    | 'tool_started'
    | 'tool_completed'
    | 'tool_failed'
    | 'source_added'
    | 'research_completed'
    | 'research_failed';
  stage: ResearchStageName;
  tool?: ResearchTool;
  source?: ResearchSource;
  summary: string | null;
  error: string | null;
  timestamp: Date;
}

export interface ResearchState {
  status: ResearchStatus;
  currentStage: ResearchStageName | null;
  stages: ResearchStage[];
  overallProgress: number; // 0-100
  sources: ResearchSource[];
  findings: string | null;
  error: string | null;
  startedAt: Date | null;
  completedAt: Date | null;
}

export const RESEARCH_STAGES: ResearchStageName[] = [
  'validate-requirements',
  'destination-research',
  'attractions-discovery',
  'transportation-research',
  'accommodation-research',
  'budget-estimation',
  'practical-info-research',
  'synthesis',
];

export const RESEARCH_STAGE_LABELS: Record<ResearchStageName, string> = {
  'validate-requirements': 'Validate trip requirements',
  'destination-research': 'Research destination and travel information',
  'attractions-discovery': 'Discover attractions and experiences',
  'transportation-research': 'Research transportation options',
  'accommodation-research': 'Research accommodation areas',
  'budget-estimation': 'Estimate category-wise expenses',
  'practical-info-research': 'Research practical travel information',
  synthesis: 'Synthesize findings and prepare trip proposal',
};

export const RESEARCH_STAGE_DESCRIPTIONS: Record<ResearchStageName, string> = {
  'validate-requirements':
    'Checking that all required trip details are present.',
  'destination-research':
    'Gathering destination details, climate, and travel information.',
  'attractions-discovery':
    'Finding attractions and experiences matching your interests.',
  'transportation-research': 'Researching flights and local transport options.',
  'accommodation-research': 'Identifying suitable accommodation areas.',
  'budget-estimation': 'Estimating costs across categories.',
  'practical-info-research': 'Collecting visas, weather, and local guidelines.',
  synthesis: 'Preparing your personalized trip proposal.',
};

export function emptyStage(name: ResearchStageName): ResearchStage {
  return {
    name,
    label: RESEARCH_STAGE_LABELS[name],
    status: 'pending',
    progress: 0,
    tools: [],
    sources: [],
    summary: null,
    error: null,
    startedAt: null,
    completedAt: null,
  };
}

export function initialResearchState(): ResearchState {
  return {
    status: 'pending',
    currentStage: null,
    stages: RESEARCH_STAGES.map((name) => emptyStage(name)),
    overallProgress: 0,
    sources: [],
    findings: null,
    error: null,
    startedAt: null,
    completedAt: null,
  };
}

export function completedResearchProgress(state: ResearchState): number {
  const total = state.stages.length;
  if (total === 0) {
    return 0;
  }
  const completed = state.stages.filter((s) => s.status === 'completed').length;
  const running = state.stages.filter((s) => s.status === 'running').length;
  const runningProgress =
    state.stages
      .filter((s) => s.status === 'running')
      .reduce((acc, s) => acc + s.progress, 0) / Math.max(running, 1);
  return Math.round(((completed + runningProgress) / total) * 100);
}

/**
 * The user-facing research steps. Internal pipeline stages are grouped into
 * these six steps so the conversation never exposes tool or node names.
 */
export type ResearchActivityStepId =
  | 'preferences'
  | 'destinations'
  | 'logistics'
  | 'expenses'
  | 'practical'
  | 'recommendations';

export interface ResearchActivityStepDefinition {
  id: ResearchActivityStepId;
  label: string;
  stages: ResearchStageName[];
}

export interface ResearchActivityStep {
  id: ResearchActivityStepId;
  label: string;
  status: ResearchStatus;
  summary: string | null;
}

export const RESEARCH_ACTIVITY_STEPS: ResearchActivityStepDefinition[] = [
  {
    id: 'preferences',
    label: 'Understanding trip preferences',
    stages: ['validate-requirements'],
  },
  {
    id: 'destinations',
    label: 'Researching destinations and attractions',
    stages: ['destination-research', 'attractions-discovery'],
  },
  {
    id: 'logistics',
    label: 'Evaluating transportation and accommodation',
    stages: ['transportation-research', 'accommodation-research'],
  },
  {
    id: 'expenses',
    label: 'Estimating travel expenses',
    stages: ['budget-estimation'],
  },
  {
    id: 'practical',
    label: 'Gathering practical travel information',
    stages: ['practical-info-research'],
  },
  {
    id: 'recommendations',
    label: 'Preparing personalized recommendations',
    stages: ['synthesis'],
  },
];

export function deriveResearchActivity(
  stages: ResearchStage[],
  runStatus: ResearchStatus
): ResearchActivityStep[] {
  const stepStatuses = RESEARCH_ACTIVITY_STEPS.map((definition) => {
    const statuses = definition.stages.map(
      (name) => stages.find((stage) => stage.name === name)?.status ?? 'pending'
    );

    if (statuses.includes('failed')) {
      return 'failed' as const;
    }
    if (statuses.every((status) => status === 'completed')) {
      return 'completed' as const;
    }
    if (statuses.includes('running')) {
      return 'running' as const;
    }
    return 'pending' as const;
  });

  const activeIndex =
    runStatus === 'running'
      ? stepStatuses.findIndex(
          (status) => status !== 'completed' && status !== 'failed'
        )
      : -1;

  return RESEARCH_ACTIVITY_STEPS.map((definition, index) => {
    const summary =
      definition.stages
        .map((name) => stages.find((stage) => stage.name === name)?.summary)
        .find((value): value is string => Boolean(value)) ?? null;

    return {
      id: definition.id,
      label: definition.label,
      status:
        index === activeIndex ? ('running' as const) : stepStatuses[index],
      summary,
    };
  });
}

/**
 * One grouped research run. The activity is anchored to the assistant message
 * that announced it, and the structured results are anchored to the message
 * that introduces the findings.
 */
export interface ResearchRun {
  id: string;
  status: ResearchStatus;
  scope: ResearchStageName[];
  stages: ResearchStage[];
  afterMessageId: string;
  resultsMessageId: string | null;
  result: ResearchResult | null;
  error: string | null;
  startedAt: Date;
  completedAt: Date | null;
}
