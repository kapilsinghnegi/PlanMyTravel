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
  backendSuggestions?: string[];
}

function textValue(field: { value: unknown }): string {
  const value = field.value;
  if (typeof value === 'string') {
    return value.toLowerCase();
  }
  if (Array.isArray(value)) {
    return value.join(' ').toLowerCase();
  }
  return '';
}

function isAlreadySatisfied(suggestion: string, profile: TripProfile): boolean {
  const lower = suggestion.toLowerCase();
  const styleText = textValue(profile.travelStyle);
  const specialText = textValue(profile.specialRequirements);
  const interestText = textValue(profile.interests);
  const stayText = textValue(profile.accommodationPreference);

  if (lower.includes('relaxed') && styleText.includes('relax')) {
    return true;
  }
  if (
    (lower.includes('quieter') || lower.includes('crowded')) &&
    (specialText.includes('crowd') || specialText.includes('quiet'))
  ) {
    return true;
  }
  if (lower.includes('local food') && interestText.includes('food')) {
    return true;
  }
  if (
    lower.includes('travel between') &&
    (specialText.includes('distance') || specialText.includes('travel'))
  ) {
    return true;
  }
  if (
    lower.includes('budget-friendly') &&
    (stayText.includes('budget') || stayText.includes('cheap'))
  ) {
    return true;
  }
  return false;
}

/**
 * Derive contextual suggestions for the AI Elements Suggestion strip.
 * Supports adaptive preference collection, normal conversation, and
 * post-research follow-up prompts while avoiding repetitive options.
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
    backendSuggestions,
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

  if (backendSuggestions && backendSuggestions.length > 0) {
    const filtered = backendSuggestions.filter(
      (item) => item.trim() && !isAlreadySatisfied(item, profile)
    );
    if (filtered.length > 0) {
      return [...new Set(filtered)].slice(0, 4);
    }
  }

  if (researchStarted || hasResearchResult) {
    const postResearchCandidates = [
      'Prefer quieter attractions',
      'Keep the itinerary relaxed',
      'Find cheaper accommodation',
      'Focus on local food',
      'Reduce travel between attractions',
    ].filter((item) => !isAlreadySatisfied(item, profile));
    return [...new Set(postResearchCandidates)].slice(0, 4);
  }

  const preResearchCandidates: string[] = [];
  if (!textValue(profile.interests)) {
    preResearchCandidates.push('Focus on local food');
  }
  if (!textValue(profile.travelStyle)) {
    preResearchCandidates.push('Keep the itinerary relaxed');
  }
  if (!textValue(profile.accommodationPreference)) {
    preResearchCandidates.push('Prefer budget-friendly hotels');
  }
  if (profile.specialRequirements.value == null) {
    preResearchCandidates.push('Prefer quieter attractions');
  }

  return [
    ...new Set([
      ...preResearchCandidates.slice(0, 3),
      'Start researching',
      'Skip preferences',
    ]),
  ];
}
