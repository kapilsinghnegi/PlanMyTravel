export type ActivityType =
  | 'attraction'
  | 'meal'
  | 'transport'
  | 'lodging'
  | 'activity'
  | 'relaxation'
  | 'custom';

export type ItineraryStatus = 'draft' | 'published' | 'archived';

export interface ItineraryActivity {
  id: string;
  dayId: string;
  orderIndex: number;
  title: string;
  description: string | null;
  activityType: ActivityType;
  startTime: string | null;
  endTime: string | null;
  durationMinutes: number | null;
  locationName: string | null;
  locationAddress: string | null;
  latitude: number | null;
  longitude: number | null;
  costAmount: number | null;
  currency: string | null;
  sourceEvidenceIds: string[];
  isCustom: boolean;
  isManuallyEdited: boolean;
  metadata: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
}

export interface ItineraryDay {
  id: string;
  itineraryId: string;
  dayNumber: number;
  date: string | null;
  title: string;
  description: string | null;
  notes: string | null;
  activityCount: number;
  activities: ItineraryActivity[];
  createdAt: string;
  updatedAt: string;
}

export interface Itinerary {
  id: string;
  tripId: string;
  versionNumber: number;
  isActive: boolean;
  status: ItineraryStatus;
  title: string;
  description: string | null;
  totalCost: number | null;
  currency: string;
  daysCount: number;
  activitiesCount: number;
  days: ItineraryDay[];
  generationMetadata: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
}

export interface ItineraryVersionSummary {
  id: string;
  tripId: string;
  versionNumber: number;
  isActive: boolean;
  status: ItineraryStatus;
  title: string;
  daysCount: number;
  activitiesCount: number;
  totalCost: number | null;
  currency: string;
  createdAt: string;
  updatedAt: string;
}

// API schema representations
export interface ApiActivityResponse {
  id: string;
  day_id: string;
  order_index: number;
  title: string;
  description: string | null;
  activity_type: ActivityType;
  start_time: string | null;
  end_time: string | null;
  duration_minutes: number | null;
  location_name: string | null;
  location_address: string | null;
  latitude: number | null;
  longitude: number | null;
  cost_amount: number | null;
  currency: string | null;
  source_evidence_ids: string[];
  is_custom: boolean;
  is_manually_edited: boolean;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ApiDayResponse {
  id: string;
  itinerary_id: string;
  day_number: number;
  date: string | null;
  title: string;
  description: string | null;
  notes: string | null;
  activity_count: number;
  activities: ApiActivityResponse[];
  created_at: string;
  updated_at: string;
}

export interface ApiItineraryResponse {
  id: string;
  trip_id: string;
  version_number: number;
  is_active: boolean;
  status: ItineraryStatus;
  title: string;
  description: string | null;
  total_cost: number | null;
  currency: string;
  days_count: number;
  activities_count: number;
  days: ApiDayResponse[];
  generation_metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ApiItineraryVersionSummary {
  id: string;
  trip_id: string;
  version_number: number;
  is_active: boolean;
  status: ItineraryStatus;
  title: string;
  days_count: number;
  activities_count: number;
  total_cost: number | null;
  currency: string;
  created_at: string;
  updated_at: string;
}

export interface ApiActivityCreateRequest {
  title: string;
  description?: string | null;
  activity_type?: ActivityType;
  start_time?: string | null;
  end_time?: string | null;
  duration_minutes?: number | null;
  location_name?: string | null;
  location_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  cost_amount?: number | null;
  currency?: string | null;
  source_evidence_ids?: string[];
  is_custom?: boolean;
  metadata?: Record<string, unknown>;
}

export interface ApiActivityUpdateRequest {
  title?: string | null;
  description?: string | null;
  activity_type?: ActivityType | null;
  start_time?: string | null;
  end_time?: string | null;
  duration_minutes?: number | null;
  location_name?: string | null;
  location_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  cost_amount?: number | null;
  currency?: string | null;
  source_evidence_ids?: string[] | null;
  is_custom?: boolean | null;
  metadata?: Record<string, unknown> | null;
}

export interface ApiDayCreateRequest {
  day_number: number;
  date?: string | null;
  title: string;
  description?: string | null;
  notes?: string | null;
  activities?: ApiActivityCreateRequest[];
}

export interface ApiItineraryCreateRequest {
  title?: string;
  description?: string | null;
  total_cost?: number | null;
  currency?: string;
  is_active?: boolean;
  days?: ApiDayCreateRequest[];
  generation_metadata?: Record<string, unknown>;
}

export interface ApiItineraryUpdateRequest {
  title?: string | null;
  description?: string | null;
  is_active?: boolean | null;
  status?: ItineraryStatus | null;
  total_cost?: number | null;
  currency?: string | null;
  generation_metadata?: Record<string, unknown> | null;
}

// Attraction Selection & Background Generation Job Types
export type AttractionSelectionState = 'recommended' | 'must_visit' | 'excluded';

export interface AttractionCandidate {
  id: string;
  name: string;
  category: string;
  description: string;
  latitude?: number | null;
  longitude?: number | null;
  estimatedDurationMinutes?: number | null;
  costEstimate?: number | null;
  currency?: string;
  sourceIds?: string[];
  locationName?: string | null;
  geographicZone?: string | null;
  openingHours?: string | null;
  bestTimeOfDay?: string | null;
  isDayTrip?: boolean;
  imageUrl?: string | null;
  imageSearchUrl?: string | null;
  imageSourceName?: string | null;
  imageSourceUrl?: string | null;
  imageSourceDomain?: string | null;
  imageAltText?: string | null;
  imageAttribution?: string | null;
  imageLicense?: string | null;
  imageLicenseUrl?: string | null;
  imageReuseStatus?: string | null;
  bookingLinks?: Array<{
    label: string;
    url: string;
    provider: string;
    linkType?: string;
  }>;
  rating?: number | null;
  reviewCount?: number | null;
  confidenceStatus?: string;
  selectionState: AttractionSelectionState;
  matchReasons?: string[];
}

export type ItineraryJobStatus =
  | 'queued'
  | 'researching'
  | 'selecting_attractions'
  | 'awaiting_attraction_review'
  | 'scheduling'
  | 'validating'
  | 'completed'
  | 'failed'
  | 'cancelled';

export interface ItineraryJob {
  id: string;
  tripId: string;
  status: ItineraryJobStatus;
  itineraryId?: string | null;
  shortlist: AttractionCandidate[];
  userSelections: Record<string, string>;
  lastError?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ApiAttractionCandidateResponse {
  id: string;
  name: string;
  category: string;
  description: string;
  latitude?: number | null;
  longitude?: number | null;
  estimated_duration_minutes?: number | null;
  cost_estimate?: number | null;
  currency?: string;
  source_ids?: string[];
  location_name?: string | null;
  geographic_zone?: string | null;
  opening_hours?: string | null;
  best_time_of_day?: string | null;
  is_day_trip?: boolean;
  image_url?: string | null;
  image_search_url?: string | null;
  image_source_name?: string | null;
  image_source_url?: string | null;
  image_source_domain?: string | null;
  image_alt_text?: string | null;
  image_attribution?: string | null;
  image_license?: string | null;
  image_license_url?: string | null;
  image_reuse_status?: string | null;
  booking_links?: Array<{
    label: string;
    url: string;
    provider: string;
    link_type?: string;
  }>;
  rating?: number | null;
  review_count?: number | null;
  confidence_status?: string;
  selection_state?: string;
  match_reasons?: string[];
}

export interface ApiItineraryJobResponse {
  id: string;
  trip_id: string;
  status: ItineraryJobStatus;
  itinerary_id?: string | null;
  shortlist: ApiAttractionCandidateResponse[];
  user_selections: Record<string, string>;
  last_error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApiAttractionReviewRequest {
  selections: Record<string, string>;
}
