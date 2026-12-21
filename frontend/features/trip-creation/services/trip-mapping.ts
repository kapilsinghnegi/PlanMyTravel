import { mapEvidenceRef, mapEvidenceSource } from './research-mapping';
import type {
  ApiBudget,
  ApiMessage,
  ApiNextQuestion,
  ApiRequirements,
  ApiTripListResponse,
  ApiTripStatus,
  ApiTripSummary,
  ApiTravelDates,
  RequirementsPatchPayload,
} from '../types/api';
import type {
  BudgetValue,
  ChatMessage,
  CollectionStatus,
  TripListResult,
  TripProfile,
  TripProfileField,
  TripProfileFieldName,
  TripQuestion,
  TripSummary,
} from '../types';

const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

const API_TO_PROFILE_FIELD: Record<string, TripProfileFieldName> = {
  destination: 'destination',
  duration_days: 'duration',
  travel_dates: 'travelDates',
  departure_location: 'departureLocation',
  travellers: 'travellers',
  budget: 'budget',
  interests: 'interests',
  travel_style: 'travelStyle',
  accommodation_preference: 'accommodationPreference',
  special_requirements: 'specialRequirements',
};

const BUDGET_PREFERENCE_LABELS: Record<string, string> = {
  low: 'Low',
  moderate: 'Moderate',
  high: 'High',
};

export function formatBudget(budget: BudgetValue): string {
  if (budget.amount == null || !budget.currency) {
    if (budget.preference) {
      const label =
        BUDGET_PREFERENCE_LABELS[budget.preference] ?? budget.preference;
      const withCurrency = budget.currency
        ? `${label} (${budget.currency})`
        : label;
      if (budget.scope === 'per person') {
        return `${withCurrency} per person`;
      }
      if (budget.scope === 'total') {
        return `${withCurrency} total`;
      }
      return withCurrency;
    }
    return budget.currency ?? 'Not specified';
  }
  const locale = budget.currency === 'INR' ? 'en-IN' : 'en-US';
  let formatted: string;
  try {
    formatted = new Intl.NumberFormat(locale, {
      style: 'currency',
      currency: budget.currency,
      maximumFractionDigits: 0,
    }).format(budget.amount);
  } catch {
    formatted = `${budget.currency} ${budget.amount.toLocaleString()}`;
  }
  if (budget.scope === 'per person') {
    return `${formatted} per person`;
  }
  if (budget.scope === 'total') {
    return `${formatted} total`;
  }
  return formatted;
}

const MONTH_NAMES_SHORT = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

function formatIsoDate(value: string): string {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) {
    return value;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (!year || !month || !day) {
    return value;
  }
  return `${day} ${MONTH_NAMES_SHORT[month - 1]} ${year}`;
}

export function formatTravelDates(dates: ApiTravelDates): string {
  if (dates.precision === 'flexible') {
    return dates.description?.trim() || 'Flexible';
  }
  if (dates.start_date && dates.end_date) {
    return `${formatIsoDate(dates.start_date)} – ${formatIsoDate(dates.end_date)}`;
  }
  if (dates.start_date) {
    return formatIsoDate(dates.start_date);
  }
  if (dates.month && dates.year) {
    return `${MONTH_NAMES[dates.month - 1]} ${dates.year}`;
  }
  if (dates.month) {
    return MONTH_NAMES[dates.month - 1];
  }
  if (dates.year) {
    return String(dates.year);
  }
  return dates.description?.trim() || 'Not specified';
}

function toBudgetValue(budget: ApiBudget | null): BudgetValue | null {
  if (!budget) {
    return null;
  }
  const hasNumeric = budget.amount != null && Boolean(budget.currency);
  const hasPreference = Boolean(budget.preference);
  if (!hasNumeric && !hasPreference) {
    return null;
  }
  return {
    amount: budget.amount ?? null,
    currency: budget.currency ?? null,
    scope:
      budget.basis === 'per_person'
        ? 'per person'
        : budget.basis === 'total'
          ? 'total'
          : null,
    ...(budget.preference != null ? { preference: budget.preference } : {}),
  };
}

function field<T>(value: T | null, status: 'known' | 'confirmed'): TripProfileField<T> {
  return {
    value,
    status: value == null ? 'unknown' : status,
    source: value == null ? null : 'user',
    updatedAt: new Date(),
  };
}

export function apiStatusToCollectionStatus(
  status: ApiTripStatus
): CollectionStatus {
  if (status === 'collecting') {
    return 'collecting';
  }
  if (status === 'awaiting_confirmation') {
    return 'confirming';
  }
  return 'confirmed';
}

function travelDatesValue(dates: ApiTravelDates | null): string | null {
  if (!dates) {
    return null;
  }
  if (
    dates.precision === 'unknown' &&
    !dates.description &&
    !dates.start_date &&
    !dates.end_date &&
    !dates.month &&
    !dates.year
  ) {
    return null;
  }
  return formatTravelDates(dates);
}

export function apiRequirementsToProfile(
  requirements: ApiRequirements,
  tripStatus: ApiTripStatus
): TripProfile {
  const essentialsConfirmed =
    tripStatus === 'collecting_optional' ||
    tripStatus === 'confirmed' ||
    tripStatus === 'ready_for_research';
  const essentialStatus = essentialsConfirmed ? 'confirmed' : 'known';
  return {
    destination: field(requirements.destination, essentialStatus),
    duration: field(
      requirements.duration_days != null
        ? `${requirements.duration_days} day${requirements.duration_days === 1 ? '' : 's'}`
        : null,
      essentialStatus
    ),
    travelDates: field(travelDatesValue(requirements.travel_dates), essentialStatus),
    departureLocation: field(requirements.departure_location, essentialStatus),
    travellers: field(requirements.travellers, essentialStatus),
    budget: field(toBudgetValue(requirements.budget), essentialStatus),
    interests: field(requirements.interests, 'known'),
    travelStyle: field(requirements.travel_style, 'known'),
    accommodationPreference: field(
      requirements.accommodation_preference,
      'known'
    ),
    specialRequirements: field(requirements.special_requirements, 'known'),
  };
}

export function apiMessagesToChatMessages(messages: ApiMessage[]): ChatMessage[] {
  const seen = new Set<string>();
  const result: ChatMessage[] = [];
  for (const message of messages) {
    if (seen.has(message.id)) {
      continue;
    }
    seen.add(message.id);
    const previous = result[result.length - 1];
    if (
      previous &&
      previous.role === message.role &&
      previous.content === message.content
    ) {
      // Defensive: never render the same turn twice after a retry or replay.
      continue;
    }
    result.push({
      id: message.id,
      role: message.role,
      content: message.content,
      createdAt: new Date(message.created_at),
      sources: message.sources?.map(mapEvidenceSource),
      evidenceRefs: message.evidence_refs?.map(mapEvidenceRef),
    });
  }
  return result;
}

function updatedField<T>(
  field: TripProfileField<T>,
  value: T | null
): TripProfileField<T> {
  return {
    value,
    status: field.status === 'confirmed' ? 'confirmed' : value == null ? 'unknown' : 'known',
    source: value == null ? null : 'user',
    updatedAt: new Date(),
  };
}

function numberFrom(value: unknown): number | null {
  const match = String(value ?? '').match(/\d+/);
  if (!match) {
    return null;
  }
  const parsed = Number.parseInt(match[0], 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function stringList(value: unknown): string[] | null {
  if (Array.isArray(value)) {
    const items = value.filter((item): item is string => typeof item === 'string');
    return items.length > 0 ? items : null;
  }
  if (typeof value === 'string') {
    const items = value
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    return items.length > 0 ? items : null;
  }
  return null;
}

function budgetFrom(value: unknown): BudgetValue | null {
  if (typeof value === 'object' && value !== null) {
    const budget = value as BudgetValue;
    if (
      (typeof budget.amount === 'number' &&
        typeof budget.currency === 'string') ||
      Boolean(budget.preference)
    ) {
      return budget;
    }
  }
  return null;
}

/**
 * Apply a Trip Details edit locally so the panel reacts immediately.
 * The server response remains the canonical source and replaces this on success.
 */
export function applyOptimisticField(
  profile: TripProfile,
  name: TripProfileFieldName,
  value: unknown
): TripProfile {
  const text = typeof value === 'string' ? value.trim() || null : null;
  switch (name) {
    case 'destination':
      return { ...profile, destination: updatedField(profile.destination, text) };
    case 'duration':
      return {
        ...profile,
        duration: updatedField(
          profile.duration,
          value == null || value === '' ? null : String(value)
        ),
      };
    case 'travelDates':
      return { ...profile, travelDates: updatedField(profile.travelDates, text) };
    case 'departureLocation':
      return {
        ...profile,
        departureLocation: updatedField(profile.departureLocation, text),
      };
    case 'travellers':
      return {
        ...profile,
        travellers: updatedField(
          profile.travellers,
          value == null || value === '' ? null : numberFrom(value)
        ),
      };
    case 'budget': {
      const nextBudget = budgetFrom(value);
      return {
        ...profile,
        budget: nextBudget
          ? updatedField(profile.budget, nextBudget)
          : { ...profile.budget, status: 'known', source: 'user', updatedAt: new Date() },
      };
    }
    case 'interests':
      return { ...profile, interests: updatedField(profile.interests, stringList(value)) };
    case 'travelStyle':
      return { ...profile, travelStyle: updatedField(profile.travelStyle, text) };
    case 'accommodationPreference':
      return {
        ...profile,
        accommodationPreference: updatedField(
          profile.accommodationPreference,
          text
        ),
      };
    case 'specialRequirements':
      return {
        ...profile,
        specialRequirements: updatedField(
          profile.specialRequirements,
          stringList(value)
        ),
      };
  }
}

export function apiNextQuestionToQuestion(
  question: ApiNextQuestion | null
): TripQuestion | null {
  if (!question) {
    return null;
  }
  const field = API_TO_PROFILE_FIELD[question.field];
  if (!field) {
    return null;
  }
  return {
    field,
    label: question.label,
    question: question.question,
    quickReplies: question.quick_replies,
    type: question.type,
  };
}

const API_FIELD_NAMES: Record<TripProfileFieldName, keyof RequirementsPatchPayload> =
  {
    destination: 'destination',
    duration: 'duration_days',
    travelDates: 'travel_dates',
    departureLocation: 'departure_location',
    travellers: 'travellers',
    budget: 'budget',
    interests: 'interests',
    travelStyle: 'travel_style',
    accommodationPreference: 'accommodation_preference',
    specialRequirements: 'special_requirements',
  };

function parsePositiveInteger(value: unknown): number | null {
  const match = String(value ?? '').match(/\d+/);
  if (!match) {
    return null;
  }
  const parsed = Number.parseInt(match[0], 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function budgetPatchValue(value: unknown): RequirementsPatchPayload['budget'] {
  if (typeof value === 'string') {
    return value.trim() || null;
  }
  if (typeof value === 'object' && value !== null) {
    const budget = value as BudgetValue;
    return {
      amount: budget.amount,
      currency: budget.currency,
      basis:
        budget.scope === 'per person'
          ? 'per_person'
          : budget.scope === 'total'
            ? 'total'
            : null,
      ...(budget.preference !== undefined
        ? { preference: budget.preference }
        : {}),
    };
  }
  return null;
}

export interface ProfileUpdateResult {
  patch?: RequirementsPatchPayload;
  error?: string;
}

export function profileUpdateToPatch(
  name: TripProfileFieldName,
  value: unknown
): ProfileUpdateResult {
  if (name === 'duration') {
    if (value == null || value === '') {
      return { patch: { duration_days: null } };
    }
    const days = parsePositiveInteger(value);
    if (days == null) {
      return { error: 'Enter the duration as a number of days, for example 5.' };
    }
    return { patch: { duration_days: days } };
  }

  if (name === 'travellers') {
    if (value == null || value === '') {
      return { patch: { travellers: null } };
    }
    const count = parsePositiveInteger(value);
    if (count == null) {
      return { error: 'Enter the number of travellers as a positive number.' };
    }
    return { patch: { travellers: count } };
  }

  const apiField = API_FIELD_NAMES[name];
  if (name === 'budget') {
    return { patch: { [apiField]: budgetPatchValue(value) } };
  }
  if (name === 'interests' || name === 'specialRequirements') {
    if (Array.isArray(value)) {
      return { patch: { [apiField]: value.filter((item) => typeof item === 'string') } };
    }
    return { patch: { [apiField]: String(value ?? '').trim() || null } };
  }
  if (typeof value === 'string') {
    return { patch: { [apiField]: value.trim() || null } };
  }
  return { patch: { [apiField]: null } };
}

export function formatTripDisplayName(
  departureLocation?: string | null,
  destination?: string | null
): string {
  const dep = departureLocation?.trim() || null;
  const dest = destination?.trim() || null;
  if (dep && dest) {
    return `${dep} to ${dest}`;
  }
  if (dest) {
    return dest;
  }
  if (dep) {
    return `${dep} trip`;
  }
  return 'Untitled draft trip';
}

export function mapTripSummaryResponse(summary: ApiTripSummary): TripSummary {
  const budget = toBudgetValue(summary.budget);
  const displayName =
    summary.display_name?.trim() ||
    formatTripDisplayName(summary.departure_location, summary.destination);

  return {
    id: summary.id,
    ownerUserId: summary.owner_user_id ?? null,
    guestSessionId: summary.guest_session_id,
    ownershipMode: summary.ownership_mode ?? (summary.owner_user_id ? 'user' : 'guest'),
    displayName,
    status: summary.status,
    lifecycleStatus: summary.lifecycle_status,
    departureLocation: summary.departure_location,
    destination: summary.destination,
    travelDatesLabel: travelDatesValue(summary.travel_dates),
    durationDays: summary.duration_days,
    travellers: summary.travellers,
    budgetLabel: budget ? formatBudget(budget) : null,
    destinationImageUrl: summary.destination_image_url,
    hasResearch: summary.has_research,
    hasItinerary: summary.has_itinerary,
    finalizedVersionNumber: summary.finalized_version_number,
    createdAt: summary.created_at,
    updatedAt: summary.updated_at,
  };
}

export function mapTripListResponse(response: ApiTripListResponse): TripListResult {
  return {
    trips: response.trips.map(mapTripSummaryResponse),
    total: response.total,
    activeCount: response.active_count,
    olderCount: response.older_count,
  };
}
