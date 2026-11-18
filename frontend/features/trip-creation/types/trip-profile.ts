import type { ResearchRun } from './research';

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
  scope: 'per person' | 'total';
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

export type CollectionStatus =
  | 'collecting'
  | 'confirming'
  | 'confirmed'
  | 'researching'
  | 'research-completed'
  | 'research-failed';

export interface TripQuestion {
  field: TripProfileFieldName;
  label: string;
  question: string;
  quickReplies: string[];
  type: 'text' | 'choice' | 'number';
}

export interface ExtractionUpdate {
  value: unknown;
  status: FieldStatus;
  source: FieldSource;
}

export interface ExtractionResult {
  updates: Partial<Record<TripProfileFieldName, ExtractionUpdate>>;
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

export interface TripWorkspaceState {
  messages: ChatMessage[];
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  isSending: boolean;
  editField: TripProfileFieldName | null;
  skippedFields: Set<TripProfileFieldName>;
  researchRuns: ResearchRun[];
  researchResult: ResearchResult | null;
  researchError: string | null;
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
    interests: emptyField<string[]>([]),
    travelStyle: emptyField<string>(),
    accommodationPreference: emptyField<string>(),
    specialRequirements: emptyField<string[]>([]),
  };
}

export const CORE_FIELDS: TripProfileFieldName[] = [
  'destination',
  'duration',
  'travelDates',
  'travellers',
];

export const QUESTION_PRIORITY: TripProfileFieldName[] = [
  'destination',
  'duration',
  'travelDates',
  'travellers',
  'budget',
  'interests',
  'departureLocation',
  'travelStyle',
  'accommodationPreference',
  'specialRequirements',
];

export function fieldLabel(name: TripProfileFieldName): string {
  const labels: Record<TripProfileFieldName, string> = {
    destination: 'Destination',
    duration: 'Duration',
    travelDates: 'Travel dates',
    departureLocation: 'Departure location',
    travellers: 'Travellers',
    budget: 'Budget',
    interests: 'Interests',
    travelStyle: 'Travel style',
    accommodationPreference: 'Accommodation',
    specialRequirements: 'Special requirements',
  };
  return labels[name];
}
