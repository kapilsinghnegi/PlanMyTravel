export type MessageRole = 'user' | 'assistant';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: Date;
  sources?: ResearchSource[];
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

export type ResearchJobStatus =
  | 'pending'
  | 'processing'
  | 'retry_scheduled'
  | 'rate_limited'
  | 'completed'
  | 'failed';

export type ResearchSourceCategory =
  | 'official'
  | 'tourism'
  | 'guide'
  | 'transport'
  | 'accommodation'
  | 'food'
  | 'safety'
  | 'other';

export type ResearchVerification = 'verified' | 'estimated' | 'unverified';

export type ResearchSynthesisStatus = 'complete' | 'incomplete';

export interface ResearchSource {
  id: string;
  title: string;
  url: string;
  domain: string;
  category: ResearchSourceCategory;
  confidence: number;
  verification: ResearchVerification;
  retrievedAt: string;
  section: string;
}

export interface ResearchInsight {
  title: string;
  detail: string;
}

export interface ResearchAttraction {
  name: string;
  category: string;
  description: string;
  location: string | null;
  estimatedDuration: string | null;
  priceNote: string | null;
  bestTime: string | null;
  sourceIds: string[];
}

export interface ResearchLocalExperience {
  name: string;
  category: string;
  description: string;
  priceNote: string | null;
  bestFor: string | null;
  sourceIds: string[];
}

export interface ResearchTransportOption {
  mode: string;
  description: string;
  costEstimate: string | null;
  tips: string | null;
  sourceIds: string[];
}

export interface ResearchTransportation {
  overview: string;
  options: ResearchTransportOption[];
}

export interface ResearchAccommodationArea {
  name: string;
  description: string;
  priceRange: string | null;
  bestFor: string | null;
  sourceIds: string[];
}

export interface ResearchAccommodation {
  overview: string;
  areas: ResearchAccommodationArea[];
}

export interface ResearchPracticalInfo {
  visa: string | null;
  safety: string | null;
  health: string | null;
  money: string | null;
  connectivity: string | null;
  localCustoms: string | null;
  bestTimeToVisit: string | null;
  packing: string | null;
  sourceIds: string[];
}

export interface ResearchBudgetItem {
  category: string;
  amount: number | null;
  note: string | null;
}

export interface ResearchStatedBudget {
  amount: number;
  currency: string;
  basis: string | null;
}

export interface ResearchBudget {
  currency: string | null;
  totalEstimate: number | null;
  perPersonEstimate: number | null;
  breakdown: ResearchBudgetItem[];
  notes: string[];
  statedBudget: ResearchStatedBudget | null;
  withinBudget: boolean | null;
}

export interface ResearchResult {
  destination: string;
  overview: string;
  highlights: string[];
  insights: ResearchInsight[];
  attractions: ResearchAttraction[];
  localExperiences: ResearchLocalExperience[];
  transportation: ResearchTransportation;
  accommodation: ResearchAccommodation;
  practicalInfo: ResearchPracticalInfo;
  budget: ResearchBudget;
  sources: ResearchSource[];
  synthesisStatus: ResearchSynthesisStatus;
  researchNotes: string[];
  schemaVersion: string;
  pricingDisclaimer: string;
}

export type ResearchStageStatus = 'pending' | 'running' | 'completed' | 'error';

export interface ResearchStage {
  key: string;
  label: string;
  status: ResearchStageStatus;
  description: string | null;
}

export interface ResearchJob {
  id: string;
  tripId: string;
  status: ResearchJobStatus;
  stages?: ResearchStage[];
  createdAt: string;
  updatedAt: string;
}

export interface ResearchState {
  job: ResearchJob | null;
  result: ResearchResult | null;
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

export type WorkspaceView =
  | 'overview'
  | 'research'
  | 'attractions'
  | 'itinerary'
  | 'budget';

export const WORKSPACE_VIEWS: WorkspaceView[] = [
  'overview',
  'research',
  'attractions',
  'itinerary',
  'budget',
];

export function workspaceViewFromSearch(search: string): WorkspaceView {
  const params = new URLSearchParams(search);
  const value = params.get('view');
  return WORKSPACE_VIEWS.includes(value as WorkspaceView)
    ? (value as WorkspaceView)
    : 'overview';
}

export function workspaceHref(view: WorkspaceView): string {
  return view === 'overview' ? '/trip/new' : `/trip/new?view=${view}`;
}
