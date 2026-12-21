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
export type ApiBudgetPreference = 'low' | 'moderate' | 'high';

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
  preference?: ApiBudgetPreference | null;
}

export type ApiLocationType =
  | 'country'
  | 'region'
  | 'city'
  | 'locality'
  | 'venue';
export type ApiCoordinateSource =
  | 'user'
  | 'provider'
  | 'research_evidence'
  | 'unknown';
export type ApiCoordinateConfidence = 'high' | 'medium' | 'low' | 'unknown';
export type ApiDestinationScopeMode =
  | 'auto'
  | 'multi_region'
  | 'country_wide';

export interface ApiNormalizedLocation {
  name: string;
  normalized_name: string;
  raw_text?: string | null;
  location_type: ApiLocationType;
  country_code?: string | null;
  country_name?: string | null;
  admin_region?: string | null;
  city?: string | null;
  locality?: string | null;
  parent_location?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinate_source?: ApiCoordinateSource;
  coordinate_confidence?: ApiCoordinateConfidence;
}

export interface ApiRequirements {
  destination: string | null;
  confirmed_destinations?: string[] | null;
  destination_scope_mode?: ApiDestinationScopeMode | null;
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
  sources?: ApiResearchSource[];
  evidence_refs?: ApiEvidenceRef[];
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
  confirmed_destinations?: string[] | string | null;
  destination_scope_mode?: ApiDestinationScopeMode | null;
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
  | 'estimated_within_budget'
  | 'near_budget'
  | 'over_budget'
  | 'incomplete_estimate'
  | 'conversion_unavailable'
  | 'stale_fx'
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

export type ApiEvidenceSourceType =
  | 'official_provider'
  | 'official_tourism'
  | 'booking_platform'
  | 'encyclopedia'
  | 'editorial_guide'
  | 'review_platform'
  | 'blog_or_social'
  | 'unknown';

export type ApiEvidenceTrustLevel = 'high' | 'medium' | 'low' | 'unverified';

export type ApiEvidenceClaimType =
  | 'fact'
  | 'price'
  | 'opening_hours'
  | 'location'
  | 'description'
  | 'availability'
  | 'transport_route'
  | 'accommodation'
  | 'booking_provider'
  | 'itinerary_item'
  | 'budget_estimate'
  | 'practical_info'
  | 'recommendation';

export type ApiEvidenceCoverageStatus =
  | 'verified'
  | 'estimated'
  | 'unverified'
  | 'unavailable';

export interface ApiEvidenceRef {
  claim_type: ApiEvidenceClaimType;
  claim_key: string;
  claim_text?: string | null;
  source_id?: string | null;
  excerpt?: string | null;
  status: ApiEvidenceCoverageStatus;
  trust_level?: ApiEvidenceTrustLevel;
  retrieved_at?: string | null;
  published_at?: string | null;
  citation_number?: number | null;
  note?: string | null;
}

export interface ApiResearchSource {
  id: string;
  title: string;
  url: string;
  publisher?: string | null;
  domain: string;
  source_type?: ApiEvidenceSourceType;
  category: ApiResearchSourceCategory;
  trust_level?: ApiEvidenceTrustLevel;
  confidence: number;
  verification: ApiResearchVerification;
  retrieved_at: string;
  published_at?: string | null;
  section: string;
  content_hash?: string | null;
  citation_number?: number | null;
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
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinate_source?: ApiCoordinateSource | null;
  coordinate_confidence?: ApiCoordinateConfidence | null;
  normalized_location?: ApiNormalizedLocation | null;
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
  evidence_refs?: ApiEvidenceRef[];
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
  coordinate_source?: ApiCoordinateSource | null;
  coordinate_confidence?: ApiCoordinateConfidence | null;
  normalized_location?: ApiNormalizedLocation | null;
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
  evidence_refs?: ApiEvidenceRef[];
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
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinate_source?: ApiCoordinateSource | null;
  coordinate_confidence?: ApiCoordinateConfidence | null;
  normalized_location?: ApiNormalizedLocation | null;
  description: string;
  meal_types?: string[];
  price_note?: string | null;
  price_amount?: number | null;
  price_currency?: string | null;
  price_scope?: ApiPriceScope;
  rating?: number | null;
  review_count?: number | null;
  source_ids: string[];
  evidence_refs?: ApiEvidenceRef[];
  booking_links?: ApiExternalLink[];
  informational_links?: ApiExternalLink[];
  opening_hours?: string | null;
  price_tier?: string | null;
  affordability_status?: string | null;
  dietary_tags?: string[];
  image?: ApiImageMetadata | null;
  confidence_status?: ApiDataConfidence;
}

export interface ApiResearchDayTrip {
  id?: string | null;
  name: string;
  region?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinate_source?: ApiCoordinateSource | null;
  coordinate_confidence?: ApiCoordinateConfidence | null;
  normalized_location?: ApiNormalizedLocation | null;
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
  evidence_refs?: ApiEvidenceRef[];
  booking_links?: ApiExternalLink[];
  informational_links?: ApiExternalLink[];
  opening_hours?: string | null;
  price_tier?: string | null;
  affordability_status?: string | null;
  dietary_tags?: string[];
  image?: ApiImageMetadata | null;
  confidence_status?: ApiDataConfidence;
}

export type ApiTransportFeasibilityStatus =
  | 'feasible'
  | 'multimodal_required'
  | 'seasonal_or_conditional'
  | 'infeasible'
  | 'unknown';

export type ApiRouteSupportStatus = 'supported' | 'unverified' | 'unavailable';

export type ApiScheduleStatus = 'verified' | 'unavailable';

export interface ApiRoadRoutingMetadata {
  provider_id: string;
  source_url: string;
  routing_profile?: string;
  origin?: string | null;
  destination?: string | null;
  estimated_distance: number;
  distance_unit: string;
  estimated_duration: number;
  duration_unit: string;
  retrieved_at?: string;
  freshness?: string;
  reliability?: string;
  attribution?: string;
  caveats?: string[];
}

export interface ApiTransportSegment {
  origin?: string | null;
  destination?: string | null;
  mode: string;
  operator?: string | null;
  duration_note?: string | null;
  transfer_details?: string | null;
  schedule_status?: ApiScheduleStatus;
  price_amount?: number | null;
  price_currency?: string | null;
  price_status?: ApiBookingPriceStatus;
  road_routing?: ApiRoadRoutingMetadata | null;
  source_ids?: string[];
  source_urls?: string[];
}

export interface ApiResearchTransportOption {
  mode: string;
  description: string;
  cost_estimate: string | null;
  tips: string | null;
  feasibility_status?: ApiTransportFeasibilityStatus;
  feasibility_note?: string | null;
  source_ids: string[];
  evidence_refs?: ApiEvidenceRef[];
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
  feasibility_status?: ApiTransportFeasibilityStatus;
  feasibility_note?: string | null;
  route_support_status?: ApiRouteSupportStatus;
  schedule_status?: ApiScheduleStatus;
  segments?: ApiTransportSegment[];
  road_routing?: ApiRoadRoutingMetadata | null;
  is_selected?: boolean;
  listing_url?: string | null;
  source_ids: string[];
  source_urls?: string[];
  evidence_refs?: ApiEvidenceRef[];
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
  evidence_refs?: ApiEvidenceRef[];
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
  evidence_refs?: ApiEvidenceRef[];
  booking_links?: ApiExternalLink[];
}

export interface ApiResearchHotelOption {
  id?: string | null;
  name: string;
  area?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinate_source?: ApiCoordinateSource | null;
  coordinate_confidence?: ApiCoordinateConfidence | null;
  normalized_location?: ApiNormalizedLocation | null;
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
  evidence_refs?: ApiEvidenceRef[];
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
  evidence_refs?: ApiEvidenceRef[];
}

export interface ApiResearchBudgetItem {
  category: string;
  amount: number | null;
  amount_min?: number | null;
  amount_max?: number | null;
  currency?: string | null;
  original_amount?: number | null;
  original_currency?: string | null;
  converted_amount?: number | null;
  fx_rate?: number | null;
  fx_rate_date?: string | null;
  fx_provider?: string | null;
  conversion_status?: string | null;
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
  source_ids?: string[];
  evidence_refs?: ApiEvidenceRef[];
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
  verified_subtotal?: number | null;
  estimated_subtotal?: number | null;
  per_person_estimate: number | null;
  breakdown: ApiResearchBudgetItem[];
  notes: string[];
  stated_budget: ApiResearchStatedBudget | null;
  within_budget: boolean | null;
  completeness_status?: ApiBudgetCompleteness;
  missing_categories?: string[];
  unpriced_categories?: string[];
  unconverted_categories?: string[];
  has_stale_fx?: boolean;
  fx_disclaimer?: string | null;
  fx_rates_used?: Array<Record<string, unknown>>;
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
  evidence_refs?: ApiEvidenceRef[];
  destination_image?: ApiImageMetadata | null;
  category_statuses?: ApiCategoryResearchStatus[];
  booking_selection_note?: string | null;
  synthesis_status: ApiResearchSynthesisStatus;
  completeness_status?: ApiResearchCompletenessStatus;
  category_snapshots?: Record<string, Record<string, unknown>>;
  research_notes: string[];
  last_researched_at?: string | null;
  destination_hierarchy?: ApiNormalizedLocation | null;
  confirmed_destinations?: string[];
  suggested_destinations?: ApiNormalizedLocation[];
  requires_destination_specificity?: boolean;
  specificity_message?: string | null;
  destination_scope_mode?: ApiDestinationScopeMode;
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
  link_type?: string;
}

export interface ApiSharedTripOverview {
  display_name: string;
  destination: string | null;
  destination_hierarchy?: ApiNormalizedLocation | null;
  confirmed_destinations?: string[];
  destination_scope_mode?: ApiDestinationScopeMode;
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
  original_amount?: number | null;
  original_currency?: string | null;
  converted_amount?: number | null;
  fx_rate?: number | null;
  fx_rate_date?: string | null;
  conversion_status?: string | null;
  scope: string;
  pricing_basis: string | null;
  price_source: string | null;
  confidence_status: ApiDataConfidence | null;
  calculation_label: string | null;
  assumption_note: string | null;
  is_missing: boolean;
  note: string | null;
  citation_numbers?: number[];
  evidence_refs?: ApiEvidenceRef[];
}

export interface ApiSharedItineraryBudgetSummary {
  total_estimated_cost: number | null;
  verified_subtotal?: number | null;
  estimated_subtotal?: number | null;
  per_person_estimate: number | null;
  budget_limit: number | null;
  currency: string;
  completeness_status: string;
  is_within_budget: boolean | null;
  budget_fit_status?: ApiBudgetFitStatus | null;
  deviation_amount: number;
  remaining_budget: number | null;
  nights: number | null;
  rooms: number | null;
  travellers: number;
  assumptions: string[];
  missing_categories: string[];
  unconverted_categories?: string[];
  has_stale_fx?: boolean;
  fx_disclaimer?: string | null;
  explanation: string | null;
  suggestions: string[];
  breakdown: ApiSharedBudgetBreakdownItem[];
}

export interface ApiSharedResearchBudgetSummary {
  currency: string | null;
  total_estimate: number | null;
  verified_subtotal?: number | null;
  estimated_subtotal?: number | null;
  per_person_estimate: number | null;
  stated_budget: ApiResearchStatedBudget | null;
  within_budget: boolean | null;
  completeness_status: ApiBudgetCompleteness;
  missing_categories: string[];
  unpriced_categories?: string[];
  unconverted_categories?: string[];
  has_stale_fx?: boolean;
  fx_disclaimer?: string | null;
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
  latitude?: number | null;
  longitude?: number | null;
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
  citation_numbers?: number[];
  evidence_refs?: ApiEvidenceRef[];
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
  latitude?: number | null;
  longitude?: number | null;
  travel_from_prev_duration_minutes?: number | null;
  travel_from_prev_distance_km?: number | null;
  travel_distance_basis?: string | null;
  cost_amount: number | null;
  currency: string | null;
  price_tier?: string | null;
  affordability_status?: string | null;
  opening_hours_verified?: boolean | null;
  citation_numbers?: number[];
  evidence_refs?: ApiEvidenceRef[];
}

export interface ApiSharedItineraryDay {
  day_number: number;
  date: string | null;
  title: string;
  description: string | null;
  notes: string | null;
  theme: string | null;
  geographic_zone: string | null;
  accommodation_anchor_name?: string | null;
  accommodation_anchor_neighborhood?: string | null;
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
  id?: string | null;
  citation_number?: number | null;
  title: string;
  url: string;
  publisher?: string | null;
  domain: string;
  source_type?: ApiEvidenceSourceType | null;
  trust_level?: ApiEvidenceTrustLevel | null;
  verification: string;
  retrieved_at?: string | null;
  published_at?: string | null;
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
  booking_readiness?: ApiSharedBookingReadinessSummary | null;
  bookings?: ApiSharedBookingItem[];
  practical_info: ApiSharedPracticalInfo | null;
  research_notes: string[];
  sources: ApiSharedSource[];
  last_researched_at: string | null;
  pricing_disclaimer: string;
}

export interface ApiSharedBookingItem {
  category: string;
  title: string;
  description: string | null;
  booking_status: string;
  travel_dates_label: string | null;
  external_provider_name: string | null;
  external_booking_url: string | null;
  primary_link_type?: string;
  alternative_links: ApiSharedExternalLink[];
  price_amount: number | null;
  currency: string | null;
  price_unit: string | null;
  converted_amount?: number | null;
  display_currency?: string | null;
  fx_rate_date?: string | null;
  conversion_status?: string | null;
  price_status: string;
  price_source_name: string | null;
  price_retrieved_at: string | null;
  citation_numbers?: number[];
  evidence_refs?: ApiEvidenceRef[];
}

export interface ApiSharedBookingReadinessSummary {
  readiness_state: string;
  status_label: string;
  summary: string;
  total_items: number;
  required_count: number;
  booked_count: number;
  pending_count: number;
  skipped_count: number;
  not_required_count: number;
  needs_review_count: number;
  outstanding_categories: string[];
}

export type ApiBookingCategory =
  | 'accommodation'
  | 'flights'
  | 'airport_transfers'
  | 'rail_journeys'
  | 'intercity_transport'
  | 'local_transport'
  | 'other_transport'
  | 'attractions'
  | 'experiences';

export type ApiBookingStatus =
  | 'not_required'
  | 'pending'
  | 'booked'
  | 'skipped';

export type ApiBookingPriceFreshness =
  | 'verified'
  | 'estimated'
  | 'unavailable'
  | 'stale';

export type ApiBookingReadinessState =
  | 'planning_complete'
  | 'bookings_pending'
  | 'partially_booked'
  | 'booking_checklist_complete';

export interface ApiBookingAlternativeLink {
  label: string;
  url: string;
  provider: string;
  link_type: string;
}

export interface ApiTripBooking {
  id: string;
  trip_id: string;
  category: ApiBookingCategory;
  title: string;
  description: string | null;
  booking_status: ApiBookingStatus;
  is_manual: boolean;
  needs_review: boolean;
  review_reason: string | null;
  travel_dates_label: string | null;
  external_provider_name: string | null;
  external_booking_url: string | null;
  primary_link_type?: string;
  alternative_links: ApiBookingAlternativeLink[];
  price_amount: number | null;
  currency: string | null;
  price_unit: string | null;
  converted_amount?: number | null;
  display_currency?: string | null;
  fx_rate?: number | null;
  fx_rate_date?: string | null;
  fx_provider?: string | null;
  conversion_status?: string | null;
  price_status: ApiBookingPriceFreshness;
  price_source_name: string | null;
  price_source_url: string | null;
  price_retrieved_at: string | null;
  price_valid_until: string | null;
  price_assumptions: string | null;
  booking_reference: string | null;
  user_notes: string | null;
  source_activity_id: string | null;
  source_accommodation_id: string | null;
  evidence_refs?: ApiEvidenceRef[];
  created_at: string;
  updated_at: string;
}

export interface ApiBookingCategoryReadiness {
  category: ApiBookingCategory;
  total_items: number;
  required_count: number;
  booked_count: number;
  pending_count: number;
  skipped_count: number;
  not_required_count: number;
  needs_review_count: number;
}

export interface ApiBookingReadiness {
  trip_id: string;
  readiness_state: ApiBookingReadinessState;
  status_label: string;
  summary: string;
  disclaimer: string;
  total_items: number;
  required_count: number;
  booked_count: number;
  pending_count: number;
  skipped_count: number;
  not_required_count: number;
  needs_review_count: number;
  completion_ratio: number;
  outstanding_categories: ApiBookingCategory[];
  categories: ApiBookingCategoryReadiness[];
}

export interface ApiTripBookingsListResponse {
  trip_id: string;
  bookings: ApiTripBooking[];
  readiness: ApiBookingReadiness;
  sources?: ApiResearchSource[];
  fx_disclaimer?: string | null;
}

export interface ApiBookingSyncResponse {
  trip_id: string;
  created_count: number;
  updated_count: number;
  preserved_booked_count: number;
  needs_review_count: number;
  bookings: ApiTripBooking[];
  readiness: ApiBookingReadiness;
  sources?: ApiResearchSource[];
  fx_disclaimer?: string | null;
}

export interface ApiCreateBookingRequest {
  category: ApiBookingCategory;
  title: string;
  description?: string | null;
  booking_status?: ApiBookingStatus;
  travel_dates_label?: string | null;
  external_provider_name?: string | null;
  external_booking_url?: string | null;
  price_amount?: number | null;
  currency?: string | null;
  price_unit?: string | null;
  price_source_name?: string | null;
  price_source_url?: string | null;
  price_assumptions?: string | null;
  booking_reference?: string | null;
  user_notes?: string | null;
}

export interface ApiUpdateBookingRequest {
  category?: ApiBookingCategory;
  title?: string;
  description?: string | null;
  booking_status?: ApiBookingStatus;
  needs_review?: boolean;
  travel_dates_label?: string | null;
  external_provider_name?: string | null;
  external_booking_url?: string | null;
  price_amount?: number | null;
  currency?: string | null;
  price_unit?: string | null;
  price_source_name?: string | null;
  price_source_url?: string | null;
  price_assumptions?: string | null;
  booking_reference?: string | null;
  user_notes?: string | null;
}

export interface ApiDeleteBookingResponse {
  id: string;
  trip_id: string;
  deleted: boolean;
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
