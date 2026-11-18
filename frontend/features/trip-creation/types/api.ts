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

export interface ApiTripState {
  trip: ApiTrip;
  messages: ApiMessage[];
  next_question: ApiNextQuestion | null;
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
