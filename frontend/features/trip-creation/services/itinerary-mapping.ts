import {
  mapEvidenceRef,
  mapEvidenceSource,
  sanitizeCoordinates,
} from '@/features/trip-creation/services/research-mapping';
import type {
  ActivityType,
  ApiActivityResponse,
  ApiAttractionCandidateResponse,
  ApiDayResponse,
  ApiItineraryComparison,
  ApiItineraryEditProposal,
  ApiItineraryJobResponse,
  ApiItineraryResponse,
  ApiItineraryVersionSummary,
  AttractionCandidate,
  Itinerary,
  ItineraryActivity,
  ItineraryComparison,
  ItineraryDay,
  ItineraryEditProposal,
  ItineraryJob,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';

export function mapActivityResponse(api: ApiActivityResponse): ItineraryActivity {
  const coords = sanitizeCoordinates(api.latitude, api.longitude);
  return {
    id: api.id,
    dayId: api.day_id,
    orderIndex: api.order_index,
    title: api.title,
    description: api.description,
    activityType: api.activity_type,
    startTime: api.start_time,
    endTime: api.end_time,
    durationMinutes: api.duration_minutes,
    locationName: api.location_name,
    locationAddress: api.location_address,
    latitude: coords.latitude,
    longitude: coords.longitude,
    costAmount: api.cost_amount,
    currency: api.currency,
    sourceEvidenceIds: api.source_evidence_ids ?? [],
    evidenceRefs: (api.evidence_refs ?? []).map(mapEvidenceRef),
    isCustom: api.is_custom ?? false,
    isManuallyEdited: api.is_manually_edited ?? false,
    manuallyEditedFields: api.manually_edited_fields ?? [],
    isMustVisit: api.is_must_visit ?? false,
    metadata: api.metadata ?? {},
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}

export function mapDayResponse(api: ApiDayResponse): ItineraryDay {
  const activities = (api.activities ?? []).map(mapActivityResponse);
  return {
    id: api.id,
    itineraryId: api.itinerary_id,
    dayNumber: api.day_number,
    date: api.date,
    title: api.title,
    description: api.description,
    notes: api.notes,
    activityCount: api.activity_count ?? activities.length,
    activities,
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}

export function mapItineraryResponse(api: ApiItineraryResponse): Itinerary {
  const days = (api.days ?? []).map(mapDayResponse);
  const activitiesCount =
    api.activities_count ??
    days.reduce((acc, d) => acc + d.activities.length, 0);

  return {
    id: api.id,
    tripId: api.trip_id,
    versionNumber: api.version_number,
    isActive: api.is_active,
    isHead: api.is_head ?? api.is_active,
    isCurrentlyFinalized:
      api.is_currently_finalized ?? (api.is_active && api.status === 'finalized'),
    wasEverFinalized:
      api.was_ever_finalized ?? Boolean(api.finalized_at || api.status === 'finalized'),
    status: api.status,
    title: api.title,
    description: api.description,
    totalCost: api.total_cost,
    currency: api.currency,
    versionSummary: api.version_summary ?? null,
    sourceType: api.source_type ?? 'initial_generation',
    sourceVersionId: api.source_version_id ?? null,
    parentVersionNumber: api.parent_version_number ?? null,
    changeStats: api.change_stats ?? {},
    finalizedAt: api.finalized_at ?? null,
    reopenedAt: api.reopened_at ?? null,
    daysCount: api.days_count ?? days.length,
    activitiesCount,
    days,
    sources: (api.sources ?? []).map(mapEvidenceSource),
    evidenceRefs: (api.evidence_refs ?? []).map(mapEvidenceRef),
    generationMetadata: api.generation_metadata ?? {},
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}

export function mapVersionSummary(
  api: ApiItineraryVersionSummary
): ItineraryVersionSummary {
  return {
    id: api.id,
    tripId: api.trip_id,
    versionNumber: api.version_number,
    isActive: api.is_active,
    isHead: api.is_head ?? api.is_active,
    isCurrentlyFinalized:
      api.is_currently_finalized ?? (api.is_active && api.status === 'finalized'),
    wasEverFinalized:
      api.was_ever_finalized ?? Boolean(api.finalized_at || api.status === 'finalized'),
    status: api.status,
    title: api.title,
    versionSummary: api.version_summary ?? null,
    sourceType: api.source_type ?? 'initial_generation',
    sourceVersionId: api.source_version_id ?? null,
    parentVersionNumber: api.parent_version_number ?? null,
    changeStats: api.change_stats ?? {},
    finalizedAt: api.finalized_at ?? null,
    reopenedAt: api.reopened_at ?? null,
    daysCount: api.days_count,
    activitiesCount: api.activities_count,
    totalCost: api.total_cost,
    currency: api.currency,
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}

export function mapItineraryProposalResponse(
  api: ApiItineraryEditProposal
): ItineraryEditProposal {
  return {
    id: api.id,
    tripId: api.trip_id,
    baseItineraryId: api.base_itinerary_id,
    baseVersionNumber: api.base_version_number,
    status: api.status,
    userRequest: api.user_request,
    operations: api.operations ?? [],
    affectedDays: api.affected_days ?? [],
    explanation: api.explanation ?? '',
    previewDiff: api.preview_diff ?? {
      items: [],
      day_changes: [],
      metadata_changes: [],
    },
    budgetImpact: api.budget_impact,
    travelTimeImpact: api.travel_time_impact,
    validationResults: api.validation_results ?? {
      is_valid: true,
      warnings: [],
      errors: [],
    },
    manualConflicts: api.manual_conflicts ?? [],
    resultingItineraryId: api.resulting_itinerary_id ?? null,
    decidedAt: api.decided_at ?? null,
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}

export function mapItineraryComparisonResponse(
  api: ApiItineraryComparison
): ItineraryComparison {
  return {
    baseVersion: mapVersionSummary(api.base_version),
    targetVersion: mapVersionSummary(api.target_version),
    diff: api.diff,
    budgetImpact: api.budget_impact,
    travelTimeImpact: api.travel_time_impact,
  };
}

export function formatActivityDuration(minutes: number | null): string | null {
  if (minutes === null || minutes <= 0) {
    return null;
  }
  const hours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  if (hours > 0 && remaining > 0) {
    return `${hours}h ${remaining}m`;
  }
  if (hours > 0) {
    return `${hours}h`;
  }
  return `${remaining}m`;
}

export function formatActivityTime(
  startTime: string | null,
  endTime: string | null
): string | null {
  if (startTime && endTime) {
    return `${startTime} – ${endTime}`;
  }
  return startTime || endTime || null;
}

export function activityTypeLabel(type: ActivityType): string {
  switch (type) {
    case 'attraction':
      return 'Attraction';
    case 'meal':
      return 'Dining';
    case 'transport':
      return 'Transit';
    case 'lodging':
      return 'Stay';
    case 'relaxation':
      return 'Leisure';
    case 'custom':
      return 'Custom';
    case 'activity':
    default:
      return 'Activity';
  }
}

export function mapAttractionCandidateResponse(
  api: ApiAttractionCandidateResponse
): AttractionCandidate {
  const rawState = api.selection_state || 'recommended';
  const selectionState =
    rawState === 'must_visit' || rawState === 'excluded' ? rawState : 'recommended';
  const coords = sanitizeCoordinates(api.latitude, api.longitude);

  return {
    id: api.id,
    name: api.name,
    category: api.category,
    description: api.description,
    latitude: coords.latitude,
    longitude: coords.longitude,
    estimatedDurationMinutes: api.estimated_duration_minutes,
    costEstimate: api.cost_estimate,
    currency: api.currency || 'USD',
    sourceIds: api.source_ids ?? [],
    locationName: api.location_name,
    geographicZone: api.geographic_zone ?? null,
    openingHours: api.opening_hours ?? null,
    bestTimeOfDay: api.best_time_of_day,
    isDayTrip: api.is_day_trip ?? false,
    imageUrl: api.image_url,
    imageSearchUrl: api.image_search_url ?? null,
    imageSourceName: api.image_source_name,
    imageSourceUrl: api.image_source_url,
    imageSourceDomain: api.image_source_domain ?? null,
    imageAltText: api.image_alt_text ?? null,
    imageAttribution: api.image_attribution,
    imageLicense: api.image_license,
    imageLicenseUrl: api.image_license_url ?? null,
    imageReuseStatus: api.image_reuse_status ?? null,
    bookingLinks: (api.booking_links ?? []).map((l) => ({
      label: l.label,
      url: l.url,
      provider: l.provider,
      linkType: l.link_type,
    })),
    rating: api.rating ?? null,
    reviewCount: api.review_count ?? null,
    confidenceStatus: api.confidence_status ?? 'estimated',
    selectionState,
    matchReasons: api.match_reasons ?? [],
  };
}

export function mapItineraryJobResponse(api: ApiItineraryJobResponse): ItineraryJob {
  const shortlist = (api.shortlist ?? []).map(mapAttractionCandidateResponse);
  return {
    id: api.id,
    tripId: api.trip_id,
    status: api.status,
    itineraryId: api.itinerary_id,
    shortlist,
    userSelections: api.user_selections ?? {},
    lastError: api.last_error,
    createdAt: api.created_at,
    updatedAt: api.updated_at,
  };
}
