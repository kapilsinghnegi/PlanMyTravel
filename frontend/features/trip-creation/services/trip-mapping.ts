import type {
  ApiBudget,
  ApiMessage,
  ApiNextQuestion,
  ApiRequirements,
  ApiTripStatus,
  ApiTravelDates,
  RequirementsPatchPayload,
} from '../types/api';
import type {
  BudgetValue,
  ChatMessage,
  CollectionStatus,
  TripProfile,
  TripProfileField,
  TripProfileFieldName,
  TripQuestion,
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

export function formatBudget(budget: BudgetValue): string {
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
  if (!budget || budget.amount == null || !budget.currency) {
    return null;
  }
  return {
    amount: budget.amount,
    currency: budget.currency,
    scope:
      budget.basis === 'per_person'
        ? 'per person'
        : budget.basis === 'total'
          ? 'total'
          : null,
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
  return messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: message.content,
    createdAt: new Date(message.created_at),
  }));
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
