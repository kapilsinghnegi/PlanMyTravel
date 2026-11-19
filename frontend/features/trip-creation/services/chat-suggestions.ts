import type {
  CollectionStatus,
  MessageRole,
  TripProfile,
  TripQuestion,
} from '../types';

export interface SuggestionContext {
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  profile: TripProfile;
  isSending: boolean;
  lastRole: MessageRole | null;
  researchStarted: boolean;
  hasResearchResult: boolean;
}

function hasValue(field: { value: unknown }): boolean {
  const value = field.value;
  if (value == null) {
    return false;
  }
  return !Array.isArray(value) || value.length > 0;
}

/**
 * Suggest replies from the assistant's current question and the trip context.
 * An empty list means the chat must render no suggestion area at all.
 */
export function buildSuggestions(context: SuggestionContext): string[] {
  const {
    collectionStatus,
    currentQuestion,
    profile,
    isSending,
    lastRole,
    researchStarted,
    hasResearchResult,
  } = context;

  if (isSending || lastRole !== 'assistant') {
    return [];
  }

  if (collectionStatus === 'collecting') {
    return currentQuestion?.quickReplies ?? [];
  }

  // The confirmation card owns its own actions, so avoid duplicating buttons.
  if (collectionStatus === 'confirming') {
    return [];
  }

  // Preferences are only useful before research has been started.
  if (researchStarted || hasResearchResult) {
    return [];
  }

  const suggestions: string[] = [];
  if (!hasValue(profile.interests)) {
    suggestions.push('Local food and culture');
  }
  if (!hasValue(profile.travelStyle)) {
    suggestions.push('A relaxed pace');
  }
  if (!hasValue(profile.accommodationPreference)) {
    suggestions.push('Boutique hotels');
  }
  if (profile.specialRequirements.value == null) {
    suggestions.push('No special requirements');
  }

  return [
    ...new Set([...suggestions.slice(0, 3), 'Start researching', 'Skip preferences']),
  ];
}
