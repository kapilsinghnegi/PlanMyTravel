import type { ApiItineraryEditProposal } from './itinerary';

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

export type ApiTripLifecycleStatus = 'active' | 'completed' | 'archived';

export interface ApiTrip {
  id: string;
  owner_user_id?: string | null;
  guest_session_id: string | null;
  ownership_mode?: 'user' | 'guest';
  status: ApiTripStatus;
  lifecycle_status?: ApiTripLifecycleStatus;
  display_name?: string;
  requirements: ApiRequirements;
  missing_required_fields: string[];
  created_at: string;
  updated_at: string;
  confirmed_at: string | null;
  guest_session_expires_at: string | null;
}

export interface ApiTripSummary {
  id: string;
  owner_user_id?: string | null;
  guest_session_id: string | null;
  ownership_mode?: 'user' | 'guest';
  display_name: string;
  status: ApiTripStatus;
  lifecycle_status: ApiTripLifecycleStatus;
  departure_location: string | null;
  destination: string | null;
  travel_dates: ApiTravelDates | null;
  duration_days: number | null;
  travellers: number | null;
  budget: ApiBudget | null;
  destination_image_url: string | null;
  has_research: boolean;
  has_itinerary: boolean;
  finalized_version_number: number | null;
  created_at: string;
  updated_at: string;
}

export interface ApiUserProfile {
  id: string;
  auth_subject: string;
  email: string | null;
  name: string | null;
  avatar_url: string | null;
  created_at: string;
}

export interface ApiGuestTripsPreviewResponse {
  claimable_count: number;
  already_claimed_count: number;
  trips: ApiTripSummary[];
}

export interface ApiClaimGuestTripsResponse {
  claimed_count: number;
  already_claimed_or_unavailable: number;
  remaining_guest_trips: number;
  claimed_trip_ids: string[];
  message: string;
}

export interface ApiTripListResponse {
  trips: ApiTripSummary[];
  total: number;
  active_count: number;
  older_count: number;
}

export interface ApiDeleteTripResponse {
  deleted: boolean;
  trip_id: string;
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
  active_proposal?: ApiItineraryEditProposal | null;
  suggested_replies?: string[];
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
  | 'booking'
  | 'review'
  | 'guide'
  | 'transport'
  | 'accommodation'
  | 'food'
  | 'safety'
  | 'other';

export type ApiDataConfidence =
  | 'verified'
  | 'outdated_possible'
  | 'estimated'
  | 'unknown';

export type ApiPriceScope =
  | 'per_person'
  | 'per_room_per_night'
  | 'per_room_per_booking'
  | 'per_person_per_night'
  | 'per_booking'
  | 'per_group'
  | 'one_time'
  | 'fixed_total'
  | 'round_trip'
  | 'daily'
  | 'unknown';

export type ApiBudgetCompleteness = 'complete' | 'partial' | 'incomplete';
export type ApiBookingPriceStatus =
  | 'verified_offer'
  | 'sourced_indicative'
  | 'estimated'
  | 'unavailable';
export type ApiBookingCategoryState =
  | 'completed'
  | 'partial'
  | 'failed'
  | 'skipped';

export type ApiResearchRunType = 'full' | 'category_retry';

export type ApiResearchCompletenessStatus =
  | 'pending'
  | 'running'
  | 'complete'
  | 'partial'
  | 'failed'
  | 'not_applicable';

export type ApiAttractionUserState =
  | 'must_visit'
  | 'selected'
  | 'excluded'
  | 'recommended';

export interface ApiCategoryResearchStatus {
  category: string;
  status: ApiBookingCategoryState;
  completeness?: ApiResearchCompletenessStatus | null;
  message?: string | null;
  option_count: number;
  last_researched_at?: string | null;
  retryable?: boolean;
  outdated?: boolean;
  outdated_reason?: string | null;
  last_error?: string | null;
}

export type ApiAccommodationTier = 'budget' | 'midrange' | 'premium';

export type ApiBudgetFitStatus =
  | 'within_budget'
  | 'near_budget'
  | 'over_budget'
  | 'incomplete_estimate'
  | 'insufficient_evidence';

export type ApiTaxesStatus = 'included' | 'excluded' | 'unknown';

export interface ApiExternalLink {
  label: string;
  url: string;
  provider: string;
  link_type?: string;
  is_external?: boolean;
  is_search_link?: boolean;
  availability_note?: string | null;
}

export interface ApiImageMetadata {
  id?: string | null;
  entity_type?: string | null;
  entity_id?: string | null;
  image_url?: string | null;
  image_search_url?: string | null;
  source_name?: string | null;
  source_url?: string | null;
  source_domain?: string | null;
  alt_text?: string | null;
  attribution?: string | null;
  license?: string | null;
  license_url?: string | null;
  reuse_status?: string | null;
  width?: number | null;
  height?: number | null;
  discovered_at?: string | null;
  validated_at?: string | null;
  image_status?: string | null;
  is_primary?: boolean;
  candidates?: ApiImageMetadata[];
}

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
  id?: string | null;
  name: string;
  category: string;
  description: string;
  location?: string | null;
  geographic_zone?: string | null;
  estimated_duration?: string | null;
  price_note: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  best_for: string | null;
  is_day_trip?: boolean;
  rating?: number | null;
  review_count?: number | null;
  source_ids: string[];
  source_urls?: string[];
  booking_links?: ApiExternalLink[];
  image?: ApiImageMetadata | null;
  last_researched_at?: string | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchAttraction {
  id?: string | null;
  name: string;
  category: string;
  description: string;
  location: string | null;
  geographic_zone?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  opening_hours?: string | null;
  estimated_duration: string | null;
  estimated_duration_minutes?: number | null;
  price_note: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  best_time: string | null;
  is_day_trip?: boolean;
  rating?: number | null;
  review_count?: number | null;
  source_ids: string[];
  source_urls?: string[];
  booking_links?: ApiExternalLink[];
  image?: ApiImageMetadata | null;
  last_researched_at?: string | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchRestaurant {
  id?: string | null;
  name: string;
  cuisine?: string;
  area?: string | null;
  geographic_zone?: string | null;
  description: string;
  meal_types?: string[];
  price_note?: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  rating?: number | null;
  review_count?: number | null;
  source_ids: string[];
  booking_links?: ApiExternalLink[];
  image?: ApiImageMetadata | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchDayTrip {
  id?: string | null;
  name: string;
  region?: string | null;
  description: string;
  distance_note?: string | null;
  travel_time_note?: string | null;
  recommended_duration?: string | null;
  price_note?: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  highlights?: string[];
  source_ids: string[];
  booking_links?: ApiExternalLink[];
  image?: ApiImageMetadata | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchTransportOption {
  mode: string;
  description: string;
  cost_estimate: string | null;
  tips: string | null;
  source_ids: string[];
}

export interface ApiResearchTransportRoute {
  id?: string | null;
  mode: string;
  departure_location?: string | null;
  arrival_location?: string | null;
  origin_code?: string | null;
  destination_code?: string | null;
  operator?: string | null;
  train_number?: string | null;
  departure_time?: string | null;
  arrival_time?: string | null;
  duration_note?: string | null;
  stops?: number | null;
  cabin_or_class?: string | null;
  price_note?: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  price_status?: ApiBookingPriceStatus;
  is_selected?: boolean;
  listing_url?: string | null;
  source_ids: string[];
  source_urls?: string[];
  booking_links?: ApiExternalLink[];
  last_researched_at?: string | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchTransferOption {
  id?: string | null;
  transfer_category?: string;
  name: string;
  provider?: string | null;
  route?: string | null;
  description: string;
  duration_note?: string | null;
  price_note?: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  price_status?: ApiBookingPriceStatus;
  is_approximate?: boolean;
  source_ids: string[];
  source_urls?: string[];
  booking_links?: ApiExternalLink[];
  last_researched_at?: string | null;
}

export interface ApiResearchTransportation {
  overview: string;
  options: ApiResearchTransportOption[];
  routes?: ApiResearchTransportRoute[];
  transfers?: ApiResearchTransferOption[];
}

export interface ApiResearchAccommodationArea {
  name: string;
  description: string;
  price_range: string | null;
  best_for: string | null;
  source_ids: string[];
  booking_links?: ApiExternalLink[];
}

export interface ApiResearchHotelOption {
  id?: string | null;
  name: string;
  area?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  accommodation_type?: string;
  description?: string | null;
  amenities?: string[];
  room_info?: string | null;
  price_per_night?: number | null;
  currency?: string | null;
  price_scope?: ApiPriceScope;
  pricing_unit?: string | null;
  source_amount?: number | null;
  source_currency?: string | null;
  price_range_min?: number | null;
  price_range_max?: number | null;
  total_stay_price?: number | null;
  total_stay_price_min?: number | null;
  total_stay_price_max?: number | null;
  nights?: number | null;
  price_status?: ApiBookingPriceStatus;
  price_note?: string | null;
  taxes_note?: string | null;
  taxes_included?: boolean | null;
  taxes_status?: ApiTaxesStatus;
  is_starting_price?: boolean;
  checkin_date?: string | null;
  checkout_date?: string | null;
  guests?: number | null;
  rooms?: number | null;
  tier?: ApiAccommodationTier | null;
  budget_fit?: ApiBudgetFitStatus | null;
  budget_fit_note?: string | null;
  rating?: number | null;
  review_count?: number | null;
  rating_source?: string | null;
  provider?: string | null;
  source_name?: string | null;
  listing_url?: string | null;
  booking_links?: ApiExternalLink[];
  image?: ApiImageMetadata | null;
  last_checked_at?: string | null;
  confidence_status?: ApiDataConfidence;
  matches_budget?: boolean | null;
  recommendation_label?: string | null;
  rank_score?: number | null;
  is_selected?: boolean;
  source_ids: string[];
  source_urls?: string[];
}

export interface ApiAccommodationTierSummary {
  tier: ApiAccommodationTier;
  label: string;
  nightly_min?: number | null;
  nightly_max?: number | null;
  total_stay_min?: number | null;
  total_stay_max?: number | null;
  currency?: string | null;
  nights: number;
  rooms: number;
  guests: number;
  price_status: ApiBookingPriceStatus;
  confidence_status: ApiDataConfidence;
  option_count: number;
  recommended_option_id?: string | null;
  recommended_option_name?: string | null;
  is_recommended_tier: boolean;
  budget_fit: ApiBudgetFitStatus;
  is_estimated: boolean;
  explanation: string;
  assumptions: string[];
  booking_links?: ApiExternalLink[];
}

export interface ApiResearchAccommodation {
  overview: string;
  areas: ApiResearchAccommodationArea[];
  hotels?: ApiResearchHotelOption[];
  tiers?: ApiAccommodationTierSummary[];
  recommended_tier?: ApiAccommodationTier | null;
  tier_recommendation_reason?: string | null;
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
  amount_min?: number | null;
  amount_max?: number | null;
  currency?: string | null;
  scope?: ApiPriceScope;
  is_missing?: boolean;
  note: string | null;
  pricing_basis?: string | null;
  unit_amount?: number | null;
  nights?: number | null;
  rooms?: number | null;
  travellers?: number | null;
  price_source?: string | null;
  confidence_status?: ApiDataConfidence | null;
  source_url?: string | null;
  calculation_label?: string | null;
  assumption_note?: string | null;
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
  completeness_status?: ApiBudgetCompleteness;
  missing_categories?: string[];
  remaining_budget?: number | null;
  shortfall_amount?: number | null;
  accommodation_estimate?: number | null;
  accommodation_estimate_min?: number | null;
  accommodation_estimate_max?: number | null;
  budget_fit?: ApiBudgetFitStatus;
  budget_fit_explanation?: string | null;
  adjustment_suggestions?: string[];
  assumptions?: string[];
  nights?: number | null;
  rooms?: number | null;
  travellers?: number | null;
  unconverted_currencies?: Record<string, number>;
}

export interface ApiResearchContent {
  destination: string;
  overview: string;
  highlights: string[];
  insights: ApiResearchInsight[];
  attractions: ApiResearchAttraction[];
  local_experiences: ApiResearchLocalExperience[];
  restaurants?: ApiResearchRestaurant[];
  day_trips?: ApiResearchDayTrip[];
  transportation: ApiResearchTransportation;
  accommodation: ApiResearchAccommodation;
  practical_info: ApiResearchPracticalInfo;
  budget: ApiResearchBudget;
  sources: ApiResearchSource[];
  destination_image?: ApiImageMetadata | null;
  category_statuses?: ApiCategoryResearchStatus[];
  booking_selection_note?: string | null;
  synthesis_status: ApiResearchSynthesisStatus;
  completeness_status?: ApiResearchCompletenessStatus;
  category_snapshots?: Record<string, Record<string, unknown>>;
  research_notes: string[];
  last_researched_at?: string | null;
  schema_version: string;
  pricing_disclaimer: string;
}

export interface ApiResearchJob {
  id: string;
  trip_id: string;
  status: ApiResearchJobStatus;
  run_type?: ApiResearchRunType;
  target_category?: string | null;
  completeness_status?: ApiResearchCompletenessStatus;
  stages?: ApiResearchStage[];
  started_at?: string | null;
  completed_at?: string | null;
  failure_reason?: string | null;
  previous_result_id?: string | null;
  idempotency_key?: string | null;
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

export interface ApiAttractionSelectionStatus {
  attraction_id: string;
  name: string;
  category?: string | null;
  state: ApiAttractionUserState;
  matched_in_research: boolean;
  is_unconfirmed: boolean;
  updated_at?: string | null;
}

export interface ApiResearchOperationOutcome {
  status: 'completed' | 'partial' | 'failed' | 'running' | 'idle';
  run_type?: ApiResearchRunType | null;
  target_category?: string | null;
  completeness_status?: ApiResearchCompletenessStatus | null;
  preserved_previous_result: boolean;
  reused_active_job: boolean;
  message?: string | null;
}

export interface ApiResearchResponse {
  job: ApiResearchJob | null;
  result: ApiResearchContent | null;
  active_jobs?: ApiResearchJob[];
  active_result_id?: string | null;
  previous_result_id?: string | null;
  outdated_categories?: Record<string, string>;
  attraction_selections?: ApiAttractionSelectionStatus[];
  operation_outcome?: ApiResearchOperationOutcome | null;
}

export type ApiShareLinkStatus = 'active' | 'expired' | 'revoked';

export interface ApiShareLink {
  id: string;
  trip_id: string;
  label: string | null;
  status: ApiShareLinkStatus;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  last_accessed_at: string | null;
  access_count: number;
}

export interface ApiCreateShareLinkResponse extends ApiShareLink {
  share_token: string;
  share_url: string;
}

export interface ApiShareLinkListResponse {
  links: ApiShareLink[];
}

export interface ApiSharedExternalLink {
  label: string;
  url: string;
  provider: string;
}

export interface ApiSharedTripOverview {
  display_name: string;
  destination: string | null;
  departure_location: string | null;
  duration_days: number | null;
  duration_nights: number | null;
  travel_dates: ApiTravelDates | null;
  travellers: number | null;
  rooms: number | null;
  travel_style: string | null;
  accommodation_preference: string | null;
  interests: string[];
  special_requirements: string[];
  stated_budget: ApiBudget | null;
}

export interface ApiSharedBudgetBreakdownItem {
  category: string;
  amount: number | null;
  amount_min: number | null;
  amount_max: number | null;
  currency: string | null;
  scope: string;
  pricing_basis: string | null;
  price_source: string | null;
  confidence_status: ApiDataConfidence | null;
  calculation_label: string | null;
  assumption_note: string | null;
  is_missing: boolean;
  note: string | null;
}

export interface ApiSharedItineraryBudgetSummary {
  total_estimated_cost: number | null;
  per_person_estimate: number | null;
  budget_limit: number | null;
  currency: string;
  completeness_status: string;
  is_within_budget: boolean | null;
  deviation_amount: number;
  remaining_budget: number | null;
  nights: number | null;
  rooms: number | null;
  travellers: number;
  assumptions: string[];
  missing_categories: string[];
  explanation: string | null;
  suggestions: string[];
  breakdown: ApiSharedBudgetBreakdownItem[];
}

export interface ApiSharedResearchBudgetSummary {
  currency: string | null;
  total_estimate: number | null;
  per_person_estimate: number | null;
  stated_budget: ApiResearchStatedBudget | null;
  within_budget: boolean | null;
  completeness_status: ApiBudgetCompleteness;
  missing_categories: string[];
  remaining_budget: number | null;
  shortfall_amount: number | null;
  accommodation_estimate: number | null;
  accommodation_estimate_min: number | null;
  accommodation_estimate_max: number | null;
  budget_fit: ApiBudgetFitStatus;
  budget_fit_explanation: string | null;
  adjustment_suggestions: string[];
  assumptions: string[];
  nights: number | null;
  rooms: number | null;
  travellers: number | null;
  breakdown: ApiSharedBudgetBreakdownItem[];
  notes: string[];
}

export interface ApiSharedHotelOption {
  name: string;
  area: string | null;
  address: string | null;
  accommodation_type: string;
  description: string | null;
  room_info: string | null;
  price_per_night: number | null;
  currency: string | null;
  price_range_min: number | null;
  price_range_max: number | null;
  total_stay_price: number | null;
  total_stay_price_min: number | null;
  total_stay_price_max: number | null;
  nights: number | null;
  price_status: ApiBookingPriceStatus;
  price_note: string | null;
  taxes_note: string | null;
  tier: ApiAccommodationTier | null;
  budget_fit: ApiBudgetFitStatus | null;
  budget_fit_note: string | null;
  rating: number | null;
  review_count: number | null;
  provider: string | null;
  listing_url: string | null;
  booking_links: ApiSharedExternalLink[];
  confidence_status: ApiDataConfidence;
  is_selected: boolean;
}

export interface ApiSharedAccommodationTier {
  tier: ApiAccommodationTier;
  label: string;
  nightly_min: number | null;
  nightly_max: number | null;
  total_stay_min: number | null;
  total_stay_max: number | null;
  currency: string | null;
  nights: number;
  rooms: number;
  guests: number;
  price_status: ApiBookingPriceStatus;
  confidence_status: ApiDataConfidence;
  option_count: number;
  recommended_option_name: string | null;
  is_recommended_tier: boolean;
  budget_fit: ApiBudgetFitStatus;
  is_estimated: boolean;
  explanation: string;
  assumptions: string[];
  booking_links: ApiSharedExternalLink[];
}

export interface ApiSharedAccommodation {
  overview: string | null;
  recommended_tier: ApiAccommodationTier | null;
  tier_recommendation_reason: string | null;
  tiers: ApiSharedAccommodationTier[];
  hotels: ApiSharedHotelOption[];
}

export interface ApiSharedItineraryActivity {
  order_index: number;
  title: string;
  description: string | null;
  activity_type: string;
  start_time: string | null;
  end_time: string | null;
  duration_minutes: number | null;
  location_name: string | null;
  location_address: string | null;
  cost_amount: number | null;
  currency: string | null;
}

export interface ApiSharedItineraryDay {
  day_number: number;
  date: string | null;
  title: string;
  description: string | null;
  notes: string | null;
  theme: string | null;
  geographic_zone: string | null;
  activities: ApiSharedItineraryActivity[];
}

export interface ApiSharedItinerary {
  version_number: number;
  status: string;
  title: string;
  description: string | null;
  total_cost: number | null;
  currency: string;
  finalized_at: string | null;
  days: ApiSharedItineraryDay[];
  budget_analysis: ApiSharedItineraryBudgetSummary | null;
  warnings: string[];
}

export interface ApiSharedPracticalInfo {
  visa: string | null;
  safety: string | null;
  health: string | null;
  money: string | null;
  connectivity: string | null;
  local_customs: string | null;
  best_time_to_visit: string | null;
  packing: string | null;
}

export interface ApiSharedSource {
  title: string;
  url: string;
  domain: string;
  verification: string;
}

export interface ApiSharedTripResponse {
  is_read_only: true;
  shared_at: string;
  expires_at: string | null;
  overview: ApiSharedTripOverview;
  research_overview: string | null;
  highlights: string[];
  budget: ApiSharedResearchBudgetSummary | null;
  accommodation: ApiSharedAccommodation | null;
  itinerary: ApiSharedItinerary | null;
  practical_info: ApiSharedPracticalInfo | null;
  research_notes: string[];
  sources: ApiSharedSource[];
  last_researched_at: string | null;
  pricing_disclaimer: string;
}

export type ApiProviderName = 'groq' | 'tavily';

export type ApiCredentialSource = 'user' | 'admin' | 'unavailable';

export interface ApiProviderMetadata {
  provider: ApiProviderName;
  display_name: string;
  purpose: string;
  configured: boolean;
  credential_source: ApiCredentialSource;
  admin_fallback_available: boolean;
  effective_ready: boolean;
  masked_key: string | null;
  status: string | null;
  last_validated_at: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
  updated_at: string | null;
}

export interface ApiProviderSettingsListResponse {
  providers: ApiProviderMetadata[];
}

export interface ApiSaveProviderKeyRequest {
  api_key: string;
  verify?: boolean;
}

export interface ApiValidateProviderKeyRequest {
  api_key?: string;
}

export interface ApiProviderValidationResponse {
  provider: ApiProviderName;
  valid: boolean;
  status: 'valid' | 'invalid' | 'quota_exceeded' | 'rate_limited' | 'unavailable';
  message: string;
  error_code: string | null;
  validated_at: string;
}

export interface ApiDeleteProviderKeyResponse {
  provider: ApiProviderName;
  deleted: boolean;
  credential_source: 'admin' | 'unavailable';
  admin_fallback_available: boolean;
}
