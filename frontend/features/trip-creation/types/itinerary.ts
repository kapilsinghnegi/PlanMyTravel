import type { EvidenceRef, ResearchSource } from './trip-profile';

export type ActivityType =
  | 'attraction'
  | 'meal'
  | 'transport'
  | 'lodging'
  | 'activity'
  | 'relaxation'
  | 'custom';

export type ItineraryStatus =
  | 'draft'
  | 'reopened'
  | 'finalized'
  | 'published'
  | 'archived';

export type EditOperationType =
  | 'ADD_ACTIVITY'
  | 'REMOVE_ACTIVITY'
  | 'UPDATE_ACTIVITY'
  | 'MOVE_ACTIVITY'
  | 'REORDER_ACTIVITIES'
  | 'UPDATE_DAY'
  | 'UPDATE_ITINERARY_METADATA';

export type ProposalStatus =
  | 'pending'
  | 'approved'
  | 'rejected'
  | 'expired'
  | 'superseded';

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
  evidenceRefs?: EvidenceRef[];
  isCustom: boolean;
  isManuallyEdited: boolean;
  manuallyEditedFields: string[];
  isMustVisit: boolean;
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

export type CheckpointSourceType =
  | 'initial_generation'
  | 'manual_save'
  | 'ai_approval'
  | 'restoration'
  | 'checkpoint';

export interface Itinerary {
  id: string;
  tripId: string;
  versionNumber: number;
  isActive: boolean;
  isHead: boolean;
  isCurrentlyFinalized: boolean;
  wasEverFinalized: boolean;
  status: ItineraryStatus;
  title: string;
  description: string | null;
  totalCost: number | null;
  currency: string;
  versionSummary: string | null;
  sourceType: CheckpointSourceType;
  sourceVersionId: string | null;
  parentVersionNumber: number | null;
  changeStats: Record<string, number>;
  finalizedAt: string | null;
  reopenedAt: string | null;
  daysCount: number;
  activitiesCount: number;
  days: ItineraryDay[];
  sources?: ResearchSource[];
  evidenceRefs?: EvidenceRef[];
  generationMetadata: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
}

export interface ItineraryVersionSummary {
  id: string;
  tripId: string;
  versionNumber: number;
  isActive: boolean;
  isHead: boolean;
  isCurrentlyFinalized: boolean;
  wasEverFinalized: boolean;
  status: ItineraryStatus;
  title: string;
  versionSummary: string | null;
  sourceType: CheckpointSourceType;
  sourceVersionId: string | null;
  parentVersionNumber: number | null;
  changeStats: Record<string, number>;
  finalizedAt: string | null;
  reopenedAt: string | null;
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
  evidence_refs?: import('./api').ApiEvidenceRef[];
  is_custom: boolean;
  is_manually_edited: boolean;
  manually_edited_fields?: string[];
  is_must_visit?: boolean;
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
  is_head?: boolean;
  is_currently_finalized?: boolean;
  was_ever_finalized?: boolean;
  status: ItineraryStatus;
  title: string;
  description: string | null;
  total_cost: number | null;
  currency: string;
  version_summary?: string | null;
  source_type?: CheckpointSourceType;
  source_version_id?: string | null;
  parent_version_number?: number | null;
  change_stats?: Record<string, number>;
  idempotency_key?: string | null;
  finalized_at?: string | null;
  reopened_at?: string | null;
  days_count: number;
  activities_count: number;
  days: ApiDayResponse[];
  sources?: import('./api').ApiResearchSource[];
  evidence_refs?: import('./api').ApiEvidenceRef[];
  generation_metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ApiItineraryVersionSummary {
  id: string;
  trip_id: string;
  version_number: number;
  is_active: boolean;
  is_head?: boolean;
  is_currently_finalized?: boolean;
  was_ever_finalized?: boolean;
  status: ItineraryStatus;
  title: string;
  version_summary?: string | null;
  source_type?: CheckpointSourceType;
  source_version_id?: string | null;
  parent_version_number?: number | null;
  change_stats?: Record<string, number>;
  finalized_at?: string | null;
  reopened_at?: string | null;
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
  is_must_visit?: boolean;
  metadata?: Record<string, unknown>;
  expected_version_number?: number | null;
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
  is_must_visit?: boolean | null;
  day_number?: number | null;
  metadata?: Record<string, unknown> | null;
  expected_version_number?: number | null;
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
  version_summary?: string | null;
  generation_metadata?: Record<string, unknown> | null;
  expected_version_number?: number | null;
}

// Unified Editing, Preview, Versioning & Lifecycle Schemas (Task 5.4)
export interface ApiDayUpdateRequest {
  title?: string | null;
  date?: string | null;
  description?: string | null;
  notes?: string | null;
  expected_version_number?: number | null;
}

export interface ApiActivityMoveRequest {
  target_day_number: number;
  target_order_index?: number | null;
  expected_version_number?: number | null;
}

export interface ApiEditOperation {
  operation_type: EditOperationType;
  day_number?: number | null;
  target_day_number?: number | null;
  activity_id?: string | null;
  ordered_activity_ids?: string[] | null;
  target_order_index?: number | null;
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
  is_custom?: boolean | null;
  is_must_visit?: boolean | null;
  day_title?: string | null;
  day_date?: string | null;
  day_description?: string | null;
  day_notes?: string | null;
  itinerary_title?: string | null;
  itinerary_description?: string | null;
  reason?: string | null;
}

export interface ApiFieldConflictDetail {
  conflict_key: string;
  field: string;
  existing_value?: string | null;
  proposed_value?: string | null;
  resolution: ConflictResolutionDecision;
}

export interface ApiManualEditConflict {
  activity_id: string;
  activity_title: string;
  day_number: number;
  conflicting_fields: string[];
  field_conflicts?: ApiFieldConflictDetail[];
  resolution: string;
  message: string;
}

export interface ApiPreviewDiffItem {
  change_type: string;
  day_number: number;
  target_day_number?: number | null;
  activity_id?: string | null;
  title: string;
  before_timing?: string | null;
  after_timing?: string | null;
  before_location?: string | null;
  after_location?: string | null;
  before_cost?: number | null;
  after_cost?: number | null;
  currency?: string | null;
  changed_fields: string[];
  protected_fields_preserved: string[];
}

export interface ApiPreviewDayDiff {
  day_number: number;
  before_title?: string | null;
  after_title?: string | null;
  before_date?: string | null;
  after_date?: string | null;
  before_description?: string | null;
  after_description?: string | null;
}

export interface ApiPreviewDiff {
  items: ApiPreviewDiffItem[];
  day_changes: ApiPreviewDayDiff[];
  metadata_changes: string[];
  content_changed?: boolean;
  has_metadata_only_changes?: boolean;
}

export interface ApiBudgetImpact {
  before_total: number | null;
  after_total: number | null;
  delta: number | null;
  currency: string;
  budget_limit: number | null;
  within_budget_before: boolean | null;
  within_budget_after: boolean | null;
  completeness_status: string;
  explanation?: string | null;
}

export interface ApiTravelTimeImpact {
  before_total_minutes: number;
  after_total_minutes: number;
  delta_minutes: number;
  affected_days: number[];
}

export interface ApiValidationSummary {
  is_valid: boolean;
  warnings: string[];
  errors: string[];
  feasibility_score_before?: number | null;
  feasibility_score_after?: number | null;
}

export interface ApiItineraryEditProposal {
  id: string;
  trip_id: string;
  base_itinerary_id: string;
  base_version_number: number;
  status: ProposalStatus;
  user_request: string;
  operations: ApiEditOperation[];
  affected_days: number[];
  explanation: string;
  preview_diff: ApiPreviewDiff;
  budget_impact: ApiBudgetImpact;
  travel_time_impact: ApiTravelTimeImpact;
  validation_results: ApiValidationSummary;
  manual_conflicts: ApiManualEditConflict[];
  resulting_itinerary_id?: string | null;
  decided_at?: string | null;
  created_at: string;
  updated_at: string;
}

export type ConflictResolutionDecision = 'preserve_manual' | 'allow_ai';

export interface ApiApproveProposalResponse {
  itinerary: ApiItineraryResponse;
  proposal: ApiItineraryEditProposal;
  checkpoint_created?: boolean;
}

export interface ApiSaveCheckpointRequest {
  operations: ApiEditOperation[];
  summary?: string | null;
  expected_version_number?: number | null;
  idempotency_key?: string | null;
}

export interface ApiSaveCheckpointResponse {
  itinerary: ApiItineraryResponse;
  checkpoint_created: boolean;
  message: string;
}

export interface ApiPublicationStatus {
  trip_id: string;
  head_itinerary_id: string | null;
  head_version_number: number | null;
  head_status: ItineraryStatus | null;
  is_head_finalized: boolean;
  official_itinerary_id: string | null;
  official_version_number: number | null;
  official_finalized_at: string | null;
  has_unpublished_draft_changes: boolean;
}

export interface ApiItineraryExport {
  exported_at: string;
  trip_id: string;
  itinerary_id: string;
  version_number: number;
  source_type: CheckpointSourceType;
  is_head: boolean;
  is_currently_finalized: boolean;
  was_ever_finalized: boolean;
  parent_version_number: number | null;
  version_summary: string | null;
  itinerary: ApiItineraryResponse;
}

export interface ApiItineraryComparison {
  base_version: ApiItineraryVersionSummary;
  target_version: ApiItineraryVersionSummary;
  diff: ApiPreviewDiff;
  budget_impact: ApiBudgetImpact;
  travel_time_impact: ApiTravelTimeImpact;
}

export interface ItineraryEditProposal {
  id: string;
  tripId: string;
  baseItineraryId: string;
  baseVersionNumber: number;
  status: ProposalStatus;
  userRequest: string;
  operations: ApiEditOperation[];
  affectedDays: number[];
  explanation: string;
  previewDiff: ApiPreviewDiff;
  budgetImpact: ApiBudgetImpact;
  travelTimeImpact: ApiTravelTimeImpact;
  validationResults: ApiValidationSummary;
  manualConflicts: ApiManualEditConflict[];
  resultingItineraryId?: string | null;
  decidedAt?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ItineraryComparison {
  baseVersion: ItineraryVersionSummary;
  targetVersion: ItineraryVersionSummary;
  diff: ApiPreviewDiff;
  budgetImpact: ApiBudgetImpact;
  travelTimeImpact: ApiTravelTimeImpact;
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
