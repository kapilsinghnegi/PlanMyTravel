export type ApiTripStatus =
  | 'collecting'
  | 'awaiting_confirmation'
  | 'collecting_optional'
  | 'confirmed'
  | 'ready_for_research';

export type ApiTravelDatePrecision =
  | 'exact'
  | 'range'
  | 'month_year'
  | 'month'
  | 'year'
  | 'flexible'
  | 'unknown';

export type ApiBudgetBasis = 'total' | 'per_person';

export interface ApiTravelDates {
  precision: ApiTravelDatePrecision;
  start_date: string | null;
  end_date: string | null;
  month: number | null;
  year: number | null;
  description: string | null;
}

export interface ApiBudget {
  amount: number | null;
  currency: string | null;
  basis: ApiBudgetBasis | null;
}

export interface ApiRequirements {
  destination: string | null;
  duration_days: number | null;
  travel_dates: ApiTravelDates | null;
  departure_location: string | null;
  travellers: number | null;
  budget: ApiBudget | null;
  interests: string[] | null;
  travel_style: string | null;
  accommodation_preference: string | null;
  special_requirements: string[] | null;
}

export interface ApiTrip {
  id: string;
  guest_session_id: string;
  status: ApiTripStatus;
  requirements: ApiRequirements;
  missing_required_fields: string[];
  created_at: string;
  updated_at: string;
  confirmed_at: string | null;
  guest_session_expires_at: string;
}

export interface ApiMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
}

export interface ApiNextQuestion {
  field: string;
  label: string;
  question: string;
  quick_replies: string[];
  type: 'text' | 'choice' | 'number';
}

export interface ApiAINotice {
  code: string;
  message: string;
}

export interface ApiTripState {
  trip: ApiTrip;
  messages: ApiMessage[];
  next_question: ApiNextQuestion | null;
  ai_notice: ApiAINotice | null;
}

export interface ApiCreateTripResponse {
  trip: ApiTrip;
  conversation_id: string;
  messages: ApiMessage[];
  next_question: ApiNextQuestion | null;
}

export interface RequirementsPatchPayload {
  destination?: string | null;
  duration_days?: number | string | null;
  travel_dates?: ApiTravelDates | string | null;
  departure_location?: string | null;
  travellers?: number | string | null;
  budget?: ApiBudget | string | null;
  interests?: string[] | string | null;
  travel_style?: string | null;
  accommodation_preference?: string | null;
  special_requirements?: string[] | string | null;
}

export type ApiResearchJobStatus =
  | 'pending'
  | 'processing'
  | 'retry_scheduled'
  | 'rate_limited'
  | 'completed'
  | 'failed';

export type ApiResearchSourceCategory =
  | 'official'
  | 'tourism'
  | 'guide'
  | 'transport'
  | 'accommodation'
  | 'food'
  | 'safety'
  | 'other';

export type ApiResearchVerification = 'verified' | 'estimated' | 'unverified';

export type ApiResearchSynthesisStatus = 'complete' | 'incomplete';

export interface ApiResearchSource {
  id: string;
  title: string;
  url: string;
  domain: string;
  category: ApiResearchSourceCategory;
  confidence: number;
  verification: ApiResearchVerification;
  retrieved_at: string;
  section: string;
}

export interface ApiResearchInsight {
  title: string;
  detail: string;
}

export interface ApiResearchLocalExperience {
  name: string;
  category: string;
  description: string;
  price_note: string | null;
  best_for: string | null;
  source_ids: string[];
}

export interface ApiResearchAttraction {
  name: string;
  category: string;
  description: string;
  location: string | null;
  estimated_duration: string | null;
  price_note: string | null;
  best_time: string | null;
  source_ids: string[];
}

export interface ApiResearchTransportOption {
  mode: string;
  description: string;
  cost_estimate: string | null;
  tips: string | null;
  source_ids: string[];
}

export interface ApiResearchTransportation {
  overview: string;
  options: ApiResearchTransportOption[];
}

export interface ApiResearchAccommodationArea {
  name: string;
  description: string;
  price_range: string | null;
  best_for: string | null;
  source_ids: string[];
}

export interface ApiResearchAccommodation {
  overview: string;
  areas: ApiResearchAccommodationArea[];
}

export interface ApiResearchPracticalInfo {
  visa: string | null;
  safety: string | null;
  health: string | null;
  money: string | null;
  connectivity: string | null;
  local_customs: string | null;
  best_time_to_visit: string | null;
  packing: string | null;
  source_ids: string[];
}

export interface ApiResearchBudgetItem {
  category: string;
  amount: number | null;
  note: string | null;
}

export interface ApiResearchStatedBudget {
  amount: number;
  currency: string;
  basis: string | null;
}

export interface ApiResearchBudget {
  currency: string | null;
  total_estimate: number | null;
  per_person_estimate: number | null;
  breakdown: ApiResearchBudgetItem[];
  notes: string[];
  stated_budget: ApiResearchStatedBudget | null;
  within_budget: boolean | null;
}

export interface ApiResearchContent {
  destination: string;
  overview: string;
  highlights: string[];
  insights: ApiResearchInsight[];
  attractions: ApiResearchAttraction[];
  local_experiences: ApiResearchLocalExperience[];
  transportation: ApiResearchTransportation;
  accommodation: ApiResearchAccommodation;
  practical_info: ApiResearchPracticalInfo;
  budget: ApiResearchBudget;
  sources: ApiResearchSource[];
  synthesis_status: ApiResearchSynthesisStatus;
  research_notes: string[];
  schema_version: string;
  pricing_disclaimer: string;
}

export interface ApiResearchJob {
  id: string;
  trip_id: string;
  status: ApiResearchJobStatus;
  stages?: ApiResearchStage[];
  created_at: string;
  updated_at: string;
}

export type ApiResearchStageStatus = 'pending' | 'running' | 'completed' | 'error';

export interface ApiResearchStage {
  key: string;
  label: string;
  status: ApiResearchStageStatus;
  description: string | null;
}

export interface ApiResearchResponse {
  job: ApiResearchJob | null;
  result: ApiResearchContent | null;
}
