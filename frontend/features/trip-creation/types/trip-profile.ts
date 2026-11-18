export type MessageRole = 'user' | 'assistant';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: Date;
}

export type FieldStatus = 'known' | 'inferred' | 'unknown' | 'confirmed';
export type FieldSource = 'user' | 'assistant';

export interface TripProfileField<T> {
  value: T | null;
  status: FieldStatus;
  source: FieldSource | null;
  updatedAt: Date;
}

export interface BudgetValue {
  amount: number;
  currency: string;
  scope: 'per person' | 'total' | null;
}

export interface TripProfile {
  destination: TripProfileField<string>;
  duration: TripProfileField<string>;
  travelDates: TripProfileField<string>;
  departureLocation: TripProfileField<string>;
  travellers: TripProfileField<number>;
  budget: TripProfileField<BudgetValue>;
  interests: TripProfileField<string[]>;
  travelStyle: TripProfileField<string>;
  accommodationPreference: TripProfileField<string>;
  specialRequirements: TripProfileField<string[]>;
}

export type TripProfileFieldName = keyof TripProfile;

export type CollectionStatus = 'collecting' | 'confirming' | 'confirmed';

export interface TripQuestion {
  field: TripProfileFieldName;
  label: string;
  question: string;
  quickReplies: string[];
  type: 'text' | 'choice' | 'number';
}

export interface ResearchAttraction {
  name: string;
  description: string;
  category: string;
}

export interface ResearchResult {
  destinationOverview: string | null;
  attractions: ResearchAttraction[];
  transportation: string | null;
  accommodation: string | null;
  practicalInfo: string | null;
  budgetEstimate: string | null;
  sources: ResearchSource[];
}

export interface ResearchSource {
  url: string;
  title: string;
  snippet: string;
}

export function emptyField<T>(value: T | null = null): TripProfileField<T> {
  return {
    value,
    status: 'unknown',
    source: null,
    updatedAt: now(),
  };
}

export function now(): Date {
  // Deterministic during SSR (prerender), actual time on the client.
  return typeof window !== 'undefined' ? new Date() : new Date(0);
}

export function emptyProfile(): TripProfile {
  return {
    destination: emptyField<string>(),
    duration: emptyField<string>(),
    travelDates: emptyField<string>(),
    departureLocation: emptyField<string>(),
    travellers: emptyField<number>(),
    budget: emptyField<BudgetValue>(),
    interests: emptyField<string[]>(),
    travelStyle: emptyField<string>(),
    accommodationPreference: emptyField<string>(),
    specialRequirements: emptyField<string[]>(),
  };
}
