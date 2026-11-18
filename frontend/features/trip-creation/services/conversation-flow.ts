import type {
  CollectionStatus,
  ExtractionResult,
  TripProfile,
  TripProfileFieldName,
  TripQuestion,
} from '../types';
import type { ResearchStageName } from '../types/research';
import { RESEARCH_STAGES } from '../types/research';
import {
  applyUpdates,
  buildChangesPrompt,
  buildClarificationMessage,
  buildCollectionReply,
  buildNoChangesMessage,
  buildResearchRunningNotice,
  buildResearchStartedMessage,
  buildReviewMessage,
  detectUserIntent,
  extractFromMessage,
  isCoreComplete,
  missingCoreFields,
  selectNextQuestion,
} from './conversation-engine';
import type { UserIntent } from './conversation-engine';
import { determineAffectedStages } from './research-service';

export interface ResearchRequest {
  scope: 'full' | 'partial';
  stages: ResearchStageName[];
}

export interface FlowState {
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  skippedFields: Set<TripProfileFieldName>;
  hasAssistantReply: boolean;
  lastResearchScope?: ResearchStageName[];
}

export interface FlowOutcome {
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  reply: string;
  intent: UserIntent;
  updates: ExtractionResult['updates'];
  research: ResearchRequest | null;
}

function requestFor(stages: ResearchStageName[]): ResearchRequest {
  const scope =
    stages.length === RESEARCH_STAGES.length ? ('full' as const) : ('partial' as const);
  return { scope, stages };
}

/**
 * The single place where a user turn is interpreted. Keeping this pure makes
 * confirmation, duplicate handling and requirement changes testable without
 * the UI or the mock research service.
 */
export function processUserMessage(state: FlowState, text: string): FlowOutcome {
  const intent = detectUserIntent(text);
  // Short answers ("Japan", "5 days") are interpreted against the field we are
  // currently asking about, falling back to the next missing core field so a
  // restored conversation still understands them.
  const expectedField =
    state.currentQuestion?.field ?? missingCoreFields(state.profile)[0];
  const extraction = extractFromMessage(text, state.profile, expectedField);
  const updates = extraction.updates;
  const hasUpdates = Object.keys(updates).length > 0;
  const nextProfile = applyUpdates(state.profile, extraction);

  const base = {
    profile: nextProfile,
    intent,
    updates,
    research: null,
  } satisfies Pick<FlowOutcome, 'profile' | 'intent' | 'updates' | 'research'>;

  if (state.collectionStatus === 'researching') {
    return {
      ...base,
      profile: state.profile,
      updates: {},
      collectionStatus: 'researching',
      currentQuestion: null,
      reply: buildResearchRunningNotice(),
    };
  }

  if (state.collectionStatus === 'research-completed') {
    if (hasUpdates) {
      const stages = determineAffectedStages(state.profile, nextProfile);
      if (stages.length === 0) {
        return {
          ...base,
          collectionStatus: 'research-completed',
          currentQuestion: null,
          reply:
            "Got it — I've noted that. Your current recommendations still apply.",
        };
      }
      return {
        ...base,
        collectionStatus: 'researching',
        currentQuestion: null,
        reply: buildResearchStartedMessage('partial'),
        research: requestFor(stages),
      };
    }

    if (intent === 'reject' || intent === 'confirm') {
      return {
        ...base,
        collectionStatus: 'research-completed',
        currentQuestion: null,
        reply: buildNoChangesMessage(),
      };
    }

    return {
      ...base,
      collectionStatus: 'research-completed',
      currentQuestion: null,
      reply: buildChangesPrompt(),
    };
  }

  if (state.collectionStatus === 'research-failed') {
    if (hasUpdates) {
      const stages = determineAffectedStages(state.profile, nextProfile);
      return {
        ...base,
        collectionStatus: 'researching',
        currentQuestion: null,
        reply: buildResearchStartedMessage('partial'),
        research: requestFor(
          stages.length > 0 ? stages : [...RESEARCH_STAGES]
        ),
      };
    }

    if (intent === 'confirm') {
      const stages =
        state.lastResearchScope && state.lastResearchScope.length > 0
          ? state.lastResearchScope
          : [...RESEARCH_STAGES];
      return {
        ...base,
        collectionStatus: 'researching',
        currentQuestion: null,
        reply: buildResearchStartedMessage(
          stages.length === RESEARCH_STAGES.length ? 'full' : 'partial'
        ),
        research: requestFor(stages),
      };
    }

    if (intent === 'reject') {
      return {
        ...base,
        collectionStatus: 'research-failed',
        currentQuestion: null,
        reply: "No problem — I'll leave your trip as it is for now.",
      };
    }

    return {
      ...base,
      collectionStatus: 'research-failed',
      currentQuestion: null,
      reply: 'Would you like me to try the research again?',
    };
  }

  if (
    state.collectionStatus === 'confirming' ||
    state.collectionStatus === 'confirmed'
  ) {
    if (hasUpdates) {
      return {
        ...base,
        collectionStatus: 'confirming',
        currentQuestion: null,
        reply: buildReviewMessage(nextProfile, updates),
      };
    }

    if (intent === 'confirm') {
      return {
        ...base,
        collectionStatus: 'researching',
        currentQuestion: null,
        reply: buildResearchStartedMessage('full'),
        research: requestFor([...RESEARCH_STAGES]),
      };
    }

    if (intent === 'reject' || intent === 'change') {
      return {
        ...base,
        collectionStatus: 'confirming',
        currentQuestion: null,
        reply: buildChangesPrompt(),
      };
    }

    return {
      ...base,
      collectionStatus: 'confirming',
      currentQuestion: null,
      reply: buildClarificationMessage(),
    };
  }

  const question = selectNextQuestion(nextProfile, state.skippedFields);

  if (isCoreComplete(nextProfile) && !question) {
    return {
      ...base,
      collectionStatus: 'confirming',
      currentQuestion: null,
      reply: buildReviewMessage(nextProfile, updates),
    };
  }

  const reply =
    intent === 'reject' && !hasUpdates && question
      ? `No problem. ${question.question}`
      : buildCollectionReply(
          nextProfile,
          updates,
          question,
          !state.hasAssistantReply
        );

  return {
    ...base,
    collectionStatus: 'collecting',
    currentQuestion: question,
    reply,
  };
}
