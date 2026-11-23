import type {
  ActivityType,
  ApiActivityResponse,
  ApiAttractionCandidateResponse,
  ApiDayResponse,
  ApiItineraryJobResponse,
  ApiItineraryResponse,
  ApiItineraryVersionSummary,
  AttractionCandidate,
  Itinerary,
  ItineraryActivity,
  ItineraryDay,
  ItineraryJob,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';

export function mapActivityResponse(api: ApiActivityResponse): ItineraryActivity {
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
    latitude: api.latitude,
    longitude: api.longitude,
    costAmount: api.cost_amount,
    currency: api.currency,
    sourceEvidenceIds: api.source_evidence_ids ?? [],
    isCustom: api.is_custom ?? false,
    isManuallyEdited: api.is_manually_edited ?? false,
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
    status: api.status,
    title: api.title,
    description: api.description,
    totalCost: api.total_cost,
    currency: api.currency,
    daysCount: api.days_count ?? days.length,
    activitiesCount,
    days,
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
    status: api.status,
    title: api.title,
    daysCount: api.days_count,
    activitiesCount: api.activities_count,
    totalCost: api.total_cost,
    currency: api.currency,
    createdAt: api.created_at,
    updatedAt: api.updated_at,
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

  return {
    id: api.id,
    name: api.name,
    category: api.category,
    description: api.description,
    latitude: api.latitude,
    longitude: api.longitude,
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
