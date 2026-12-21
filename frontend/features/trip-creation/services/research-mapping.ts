import type {
  ApiEvidenceRef,
  ApiExternalLink,
  ApiImageMetadata,
  ApiNormalizedLocation,
  ApiResearchContent,
  ApiResearchJob,
  ApiResearchResponse,
  ApiResearchSource,
  ApiRoadRoutingMetadata,
  ApiTransportSegment,
} from '../types/api';
import type {
  BookingPriceStatus,
  DataConfidence,
  EvidenceRef,
  ExternalLink,
  ImageMetadata,
  NormalizedLocation,
  ResearchJob,
  ResearchJobStatus,
  ResearchResult,
  ResearchSource,
  ResearchSourceCategory,
  ResearchState,
  ResearchVerification,
  RoadRoutingMetadata,
  RouteSupportStatus,
  ScheduleStatus,
  TransportFeasibilityStatus,
  TransportSegment,
} from '../types';

const SOURCE_CATEGORY_LABELS: Record<ResearchSourceCategory, string> = {
  official: 'Official',
  tourism: 'Tourism',
  booking: 'Booking',
  review: 'Review',
  guide: 'Guide',
  transport: 'Transport',
  accommodation: 'Stay',
  food: 'Food',
  safety: 'Safety',
  other: 'Source',
};

const VERIFICATION_LABELS: Record<ResearchVerification, string> = {
  verified: 'Verified source',
  estimated: 'Estimated',
  unverified: 'Unverified',
  stale: 'Stale source',
};

const CONFIDENCE_LABELS: Record<DataConfidence, string> = {
  verified: 'Verified',
  outdated_possible: 'Check currency',
  estimated: 'Estimated',
  unknown: 'Unverified',
};

const PRICING_BASIS_LABELS: Record<string, string> = {
  per_person: 'Per person',
  per_room_per_night: 'Per room / night',
  per_room_per_booking: 'Per room / booking',
  per_person_per_night: 'Per person / night',
  per_booking: 'Per booking',
  per_group: 'Per group',
  one_time: 'Fixed total',
  fixed_total: 'Fixed total',
  round_trip: 'Round trip / person',
  daily: 'Per day',
  unknown: 'Unverified',
};

export function formatPricingBasisLabel(basis?: string | null): string | null {
  if (!basis) return null;
  const key = basis.toLowerCase().trim();
  return PRICING_BASIS_LABELS[key] ?? basis.replace(/_/g, ' ');
}

const PRICE_SOURCE_LABELS: Record<string, string> = {
  verified: 'Verified',
  research_estimate: 'Estimated',
  user_entered: 'User entered',
  unverified: 'Unverified',
  missing: 'Missing',
};

export function formatPriceSourceLabel(source?: string | null): string | null {
  if (!source) return null;
  const key = source.toLowerCase().trim();
  return PRICE_SOURCE_LABELS[key] ?? null;
}

export function googleImagesSearchUrl(
  name: string,
  destination?: string | null,
  category?: string | null
): string {
  const parts = [name.trim()];
  if (destination && destination.trim()) {
    const dest = destination.trim();
    if (!name.toLowerCase().includes(dest.toLowerCase())) {
      parts.push(dest);
    }
  }
  if (category && category.trim()) {
    const cat = category.trim();
    if (
      !name.toLowerCase().includes(cat.toLowerCase()) &&
      !['attraction', 'landmark', 'experience', 'activity'].includes(cat.toLowerCase())
    ) {
      parts.push(cat);
    }
  }
  return `https://www.google.com/search?tbm=isch&q=${encodeURIComponent(parts.join(' '))}`;
}

function mapExternalLinks(links?: ApiExternalLink[]): ExternalLink[] {
  return (links ?? []).map((l) => {
    const lt = l.link_type ?? 'search_results';
    return {
      label: l.label,
      url: l.url,
      provider: l.provider,
      linkType: lt,
      isExternal: l.is_external ?? true,
      isSearchLink: l.is_search_link ?? (lt === 'search' || lt === 'search_results'),
      availabilityNote: l.availability_note ?? null,
    };
  });
}

export function mapImageMetadata(
  img?: ApiImageMetadata | null,
  fallbackName?: string,
  destination?: string
): ImageMetadata | null {
  if (!img && !fallbackName) {
    return null;
  }
  return {
    id: img?.id ?? null,
    entityType: img?.entity_type ?? null,
    entityId: img?.entity_id ?? null,
    imageUrl: img?.image_url ?? null,
    imageSearchUrl:
      img?.image_search_url ??
      (fallbackName ? googleImagesSearchUrl(fallbackName, destination) : null),
    sourceName: img?.source_name ?? null,
    sourceUrl: img?.source_url ?? null,
    sourceDomain: img?.source_domain ?? null,
    altText: img?.alt_text ?? null,
    attribution: img?.attribution ?? null,
    license: img?.license ?? null,
    licenseUrl: img?.license_url ?? null,
    reuseStatus: img?.reuse_status ?? null,
    width: img?.width ?? null,
    height: img?.height ?? null,
    discoveredAt: img?.discovered_at ?? null,
    validatedAt: img?.validated_at ?? null,
    imageStatus: img?.image_status ?? null,
    isPrimary: img?.is_primary ?? true,
    candidates: img?.candidates
      ?.map((c) => mapImageMetadata(c))
      .filter((c): c is ImageMetadata => c !== null),
  };
}

export function mapResearchJob(job: ApiResearchJob): ResearchJob {
  return {
    id: job.id,
    tripId: job.trip_id,
    status: job.status,
    runType: job.run_type ?? 'full',
    targetCategory: job.target_category ?? null,
    completenessStatus: job.completeness_status,
    stages: job.stages?.map((s) => ({
      key: s.key,
      label: s.label,
      status: s.status,
      description: s.description,
    })),
    startedAt: job.started_at ?? null,
    completedAt: job.completed_at ?? null,
    failureReason: job.failure_reason ?? null,
    previousResultId: job.previous_result_id ?? null,
    idempotencyKey: job.idempotency_key ?? null,
    createdAt: job.created_at,
    updatedAt: job.updated_at,
  };
}

export function sanitizeCoordinates(
  lat?: number | null,
  lon?: number | null
): { latitude: number | null; longitude: number | null } {
  if (
    typeof lat !== 'number' ||
    typeof lon !== 'number' ||
    !Number.isFinite(lat) ||
    !Number.isFinite(lon) ||
    lat < -90 ||
    lat > 90 ||
    lon < -180 ||
    lon > 180 ||
    (lat === 0 && lon === 0)
  ) {
    return { latitude: null, longitude: null };
  }
  return { latitude: lat, longitude: lon };
}

export function mapNormalizedLocation(
  loc?: ApiNormalizedLocation | null
): NormalizedLocation | null {
  if (!loc) return null;
  const coords = sanitizeCoordinates(loc.latitude, loc.longitude);
  return {
    name: loc.name,
    normalizedName: loc.normalized_name,
    rawText: loc.raw_text ?? null,
    locationType: loc.location_type,
    countryCode: loc.country_code ?? null,
    countryName: loc.country_name ?? null,
    adminRegion: loc.admin_region ?? null,
    city: loc.city ?? null,
    locality: loc.locality ?? null,
    parentLocation: loc.parent_location ?? null,
    latitude: coords.latitude,
    longitude: coords.longitude,
    coordinateSource: loc.coordinate_source ?? 'unknown',
    coordinateConfidence: loc.coordinate_confidence ?? 'unknown',
  };
}

export function mapEvidenceSource(source: ApiResearchSource): ResearchSource {
  return {
    id: source.id,
    title: source.title,
    url: source.url,
    publisher: source.publisher ?? null,
    domain: source.domain,
    sourceType: source.source_type ?? 'unknown',
    category: source.category ?? 'other',
    trustLevel: source.trust_level ?? 'unverified',
    confidence: source.confidence ?? 0.8,
    verification: source.verification ?? 'unverified',
    retrievedAt: source.retrieved_at,
    publishedAt: source.published_at ?? null,
    section: source.section ?? 'general',
    contentHash: source.content_hash ?? null,
    citationNumber: source.citation_number ?? null,
  };
}

export function mapEvidenceRef(ref: ApiEvidenceRef): EvidenceRef {
  return {
    claimType: ref.claim_type,
    claimKey: ref.claim_key,
    claimText: ref.claim_text ?? null,
    sourceId: ref.source_id ?? null,
    excerpt: ref.excerpt ?? null,
    status: ref.status,
    trustLevel: ref.trust_level ?? 'unverified',
    retrievedAt: ref.retrieved_at ?? null,
    publishedAt: ref.published_at ?? null,
    citationNumber: ref.citation_number ?? null,
    note: ref.note ?? null,
  };
}

export function mapEvidenceRefs(refs?: ApiEvidenceRef[] | null): EvidenceRef[] {
  return (refs ?? []).map(mapEvidenceRef);
}

function mapRoadRouting(
  raw: ApiRoadRoutingMetadata | null | undefined
): RoadRoutingMetadata | null {
  if (!raw) return null;
  return {
    providerId: raw.provider_id,
    sourceUrl: raw.source_url,
    routingProfile: raw.routing_profile,
    origin: raw.origin ?? null,
    destination: raw.destination ?? null,
    estimatedDistance: raw.estimated_distance,
    distanceUnit: raw.distance_unit,
    estimatedDuration: raw.estimated_duration,
    durationUnit: raw.duration_unit,
    retrievedAt: raw.retrieved_at,
    freshness: raw.freshness,
    reliability: raw.reliability,
    attribution: raw.attribution,
    caveats: raw.caveats ?? [],
  };
}

function mapTransportSegment(seg: ApiTransportSegment): TransportSegment {
  return {
    origin: seg.origin ?? null,
    destination: seg.destination ?? null,
    mode: seg.mode,
    operator: seg.operator ?? null,
    durationNote: seg.duration_note ?? null,
    transferDetails: seg.transfer_details ?? null,
    scheduleStatus: seg.schedule_status ?? 'unavailable',
    priceAmount: seg.price_amount ?? null,
    priceCurrency: seg.price_currency ?? null,
    priceStatus: seg.price_status ?? 'unavailable',
    roadRouting: mapRoadRouting(seg.road_routing),
    sourceIds: seg.source_ids ?? [],
    sourceUrls: seg.source_urls ?? [],
  };
}

export function apiResearchToResult(
  content: ApiResearchContent | null
): ResearchResult | null {
  if (!content) {
    return null;
  }
  const dest = content.destination;
  return {
    destination: dest,
    overview: content.overview,
    highlights: content.highlights,
    insights: (content.insights ?? []).map((insight) => ({
      title: insight.title,
      detail: insight.detail,
    })),
    attractions: (content.attractions ?? []).map((attraction) => {
      const coords = sanitizeCoordinates(
        attraction.latitude,
        attraction.longitude
      );
      return {
        id: attraction.id ?? null,
        name: attraction.name,
        category: attraction.category,
        description: attraction.description,
        location: attraction.location,
        geographicZone: attraction.geographic_zone ?? null,
        address: attraction.address ?? null,
        latitude: coords.latitude,
        longitude: coords.longitude,
        coordinateSource: attraction.coordinate_source ?? null,
        coordinateConfidence: attraction.coordinate_confidence ?? null,
        normalizedLocation: mapNormalizedLocation(
          attraction.normalized_location
        ),
        openingHours: attraction.opening_hours ?? null,
        estimatedDuration: attraction.estimated_duration,
        priceNote: attraction.price_note,
        priceAmount: attraction.price_amount ?? null,
        priceCurrency: attraction.price_currency ?? null,
        priceScope: attraction.price_scope ?? 'per_person',
        bestTime: attraction.best_time,
        isDayTrip: attraction.is_day_trip ?? false,
        rating: attraction.rating ?? null,
        reviewCount: attraction.review_count ?? null,
        sourceIds: attraction.source_ids ?? [],
        sourceUrls: attraction.source_urls ?? [],
        evidenceRefs: mapEvidenceRefs(attraction.evidence_refs),
        bookingLinks: mapExternalLinks(attraction.booking_links),
        image: mapImageMetadata(attraction.image, attraction.name, dest),
        confidenceStatus: attraction.confidence_status ?? 'estimated',
      };
    }),
    localExperiences: (content.local_experiences ?? []).map((experience) => {
      const coords = sanitizeCoordinates(
        experience.latitude,
        experience.longitude
      );
      return {
        id: experience.id ?? null,
        name: experience.name,
        category: experience.category,
        description: experience.description,
        location: experience.location ?? null,
        geographicZone: experience.geographic_zone ?? null,
        address: experience.address ?? null,
        latitude: coords.latitude,
        longitude: coords.longitude,
        coordinateSource: experience.coordinate_source ?? null,
        coordinateConfidence: experience.coordinate_confidence ?? null,
        normalizedLocation: mapNormalizedLocation(
          experience.normalized_location
        ),
        estimatedDuration: experience.estimated_duration ?? null,
        priceNote: experience.price_note,
        bestFor: experience.best_for,
        isDayTrip: experience.is_day_trip ?? false,
        rating: experience.rating ?? null,
        reviewCount: experience.review_count ?? null,
        sourceIds: experience.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(experience.evidence_refs),
        bookingLinks: mapExternalLinks(experience.booking_links),
        image: mapImageMetadata(experience.image, experience.name, dest),
        confidenceStatus: experience.confidence_status ?? 'estimated',
      };
    }),
    restaurants: (content.restaurants ?? []).map((rest) => {
      const coords = sanitizeCoordinates(rest.latitude, rest.longitude);
      return {
        id: rest.id ?? null,
        name: rest.name,
        cuisine: rest.cuisine ?? 'Local Cuisine',
        area: rest.area ?? null,
        geographicZone: rest.geographic_zone ?? null,
        address: rest.address ?? null,
        latitude: coords.latitude,
        longitude: coords.longitude,
        coordinateSource: rest.coordinate_source ?? null,
        coordinateConfidence: rest.coordinate_confidence ?? null,
        normalizedLocation: mapNormalizedLocation(rest.normalized_location),
        description: rest.description,
        mealTypes: rest.meal_types ?? [],
        priceNote: rest.price_note ?? null,
        rating: rest.rating ?? null,
        reviewCount: rest.review_count ?? null,
        sourceIds: rest.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(rest.evidence_refs),
        bookingLinks: mapExternalLinks(rest.booking_links),
        informationalLinks: mapExternalLinks(rest.informational_links),
        openingHours: rest.opening_hours ?? null,
        priceTier: rest.price_tier ?? null,
        affordabilityStatus: rest.affordability_status ?? null,
        dietaryTags: rest.dietary_tags ?? [],
        image: mapImageMetadata(rest.image, rest.name, dest),
        confidenceStatus: rest.confidence_status ?? 'estimated',
      };
    }),
    dayTrips: (content.day_trips ?? []).map((dt) => {
      const coords = sanitizeCoordinates(dt.latitude, dt.longitude);
      return {
        id: dt.id ?? null,
        name: dt.name,
        region: dt.region ?? null,
        address: dt.address ?? null,
        latitude: coords.latitude,
        longitude: coords.longitude,
        coordinateSource: dt.coordinate_source ?? null,
        coordinateConfidence: dt.coordinate_confidence ?? null,
        normalizedLocation: mapNormalizedLocation(dt.normalized_location),
        description: dt.description,
        distanceNote: dt.distance_note ?? null,
        travelTimeNote: dt.travel_time_note ?? null,
        recommendedDuration: dt.recommended_duration ?? null,
        priceNote: dt.price_note ?? null,
        highlights: dt.highlights ?? [],
        sourceIds: dt.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(dt.evidence_refs),
        bookingLinks: mapExternalLinks(dt.booking_links),
        image: mapImageMetadata(dt.image, dt.name, dest),
        confidenceStatus: dt.confidence_status ?? 'estimated',
      };
    }),
    transportation: {
      overview: content.transportation?.overview ?? '',
      options: (content.transportation?.options ?? []).map((option) => ({
        mode: option.mode,
        description: option.description,
        costEstimate: option.cost_estimate,
        tips: option.tips,
        feasibilityStatus: option.feasibility_status,
        feasibilityNote: option.feasibility_note ?? null,
        sourceIds: option.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(option.evidence_refs),
      })),
      routes: (content.transportation?.routes ?? []).map((route) => ({
        id: route.id ?? null,
        mode: route.mode,
        departureLocation: route.departure_location ?? null,
        arrivalLocation: route.arrival_location ?? null,
        originCode: route.origin_code ?? null,
        destinationCode: route.destination_code ?? null,
        operator: route.operator ?? null,
        trainNumber: route.train_number ?? null,
        departureTime: route.departure_time ?? null,
        arrivalTime: route.arrival_time ?? null,
        durationNote: route.duration_note ?? null,
        stops: route.stops ?? null,
        cabinOrClass: route.cabin_or_class ?? null,
        priceNote: route.price_note ?? null,
        priceAmount: route.price_amount ?? null,
        priceCurrency: route.price_currency ?? null,
        priceScope: route.price_scope ?? 'round_trip',
        priceStatus: route.price_status ?? 'estimated',
        feasibilityStatus: route.feasibility_status,
        feasibilityNote: route.feasibility_note ?? null,
        routeSupportStatus: route.route_support_status,
        scheduleStatus: route.schedule_status,
        segments: (route.segments ?? []).map(mapTransportSegment),
        roadRouting: mapRoadRouting(route.road_routing),
        isSelected: route.is_selected ?? false,
        listingUrl: route.listing_url ?? null,
        sourceIds: route.source_ids ?? [],
        sourceUrls: route.source_urls ?? [],
        evidenceRefs: mapEvidenceRefs(route.evidence_refs),
        bookingLinks: mapExternalLinks(route.booking_links),
        lastResearchedAt: route.last_researched_at ?? null,
        confidenceStatus: route.confidence_status ?? 'estimated',
      })),
      transfers: (content.transportation?.transfers ?? []).map((tr) => ({
        id: tr.id ?? null,
        transferCategory: tr.transfer_category ?? 'transfer',
        name: tr.name,
        provider: tr.provider ?? null,
        route: tr.route ?? null,
        description: tr.description,
        durationNote: tr.duration_note ?? null,
        priceNote: tr.price_note ?? null,
        priceAmount: tr.price_amount ?? null,
        priceCurrency: tr.price_currency ?? null,
        priceScope: tr.price_scope ?? 'one_time',
        priceStatus: tr.price_status ?? 'estimated',
        isApproximate: tr.is_approximate ?? true,
        sourceIds: tr.source_ids ?? [],
        sourceUrls: tr.source_urls ?? [],
        evidenceRefs: mapEvidenceRefs(tr.evidence_refs),
        bookingLinks: mapExternalLinks(tr.booking_links),
        lastResearchedAt: tr.last_researched_at ?? null,
      })),
    },
    accommodation: {
      overview: content.accommodation?.overview ?? '',
      areas: (content.accommodation?.areas ?? []).map((area) => ({
        name: area.name,
        description: area.description,
        priceRange: area.price_range,
        bestFor: area.best_for,
        sourceIds: area.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(area.evidence_refs),
        bookingLinks: mapExternalLinks(area.booking_links),
      })),
      hotels: (content.accommodation?.hotels ?? []).map((h) => {
        const coords = sanitizeCoordinates(h.latitude, h.longitude);
        return {
          id: h.id ?? null,
          name: h.name,
          area: h.area ?? null,
          address: h.address ?? null,
          latitude: coords.latitude,
          longitude: coords.longitude,
          coordinateSource: h.coordinate_source ?? null,
          coordinateConfidence: h.coordinate_confidence ?? null,
          normalizedLocation: mapNormalizedLocation(h.normalized_location),
          accommodationType: h.accommodation_type ?? 'Hotel',
        description: h.description ?? null,
        amenities: h.amenities ?? [],
        roomInfo: h.room_info ?? null,
        pricePerNight: h.price_per_night ?? null,
        currency: h.currency ?? null,
        priceScope: h.price_scope ?? 'per_room_per_night',
        pricingUnit: h.pricing_unit ?? null,
        sourceAmount: h.source_amount ?? null,
        sourceCurrency: h.source_currency ?? null,
        priceRangeMin: h.price_range_min ?? null,
        priceRangeMax: h.price_range_max ?? null,
        totalStayPrice: h.total_stay_price ?? null,
        totalStayPriceMin: h.total_stay_price_min ?? null,
        totalStayPriceMax: h.total_stay_price_max ?? null,
        nights: h.nights ?? null,
        priceStatus: h.price_status ?? 'estimated',
        priceNote: h.price_note ?? null,
        taxesNote: h.taxes_note ?? null,
        taxesIncluded: h.taxes_included ?? null,
        taxesStatus: h.taxes_status ?? 'unknown',
        isStartingPrice: h.is_starting_price ?? false,
        checkinDate: h.checkin_date ?? null,
        checkoutDate: h.checkout_date ?? null,
        guests: h.guests ?? null,
        rooms: h.rooms ?? null,
        tier: h.tier ?? null,
        budgetFit: h.budget_fit ?? null,
        budgetFitNote: h.budget_fit_note ?? null,
        rating: h.rating ?? null,
        reviewCount: h.review_count ?? null,
        ratingSource: h.rating_source ?? null,
        provider: h.provider ?? null,
        sourceName: h.source_name ?? null,
        listingUrl: h.listing_url ?? null,
        bookingLinks: mapExternalLinks(h.booking_links),
        image: mapImageMetadata(h.image, h.name, dest),
        lastCheckedAt: h.last_checked_at ?? null,
        confidenceStatus: h.confidence_status ?? 'estimated',
        matchesBudget: h.matches_budget ?? null,
        recommendationLabel: h.recommendation_label ?? null,
        rankScore: h.rank_score ?? null,
        isSelected: h.is_selected ?? false,
        sourceIds: h.source_ids ?? [],
        sourceUrls: h.source_urls ?? [],
        evidenceRefs: mapEvidenceRefs(h.evidence_refs),
        };
      }),
      tiers: (content.accommodation?.tiers ?? []).map((t) => ({
        tier: t.tier,
        label: t.label,
        nightlyMin: t.nightly_min ?? null,
        nightlyMax: t.nightly_max ?? null,
        totalStayMin: t.total_stay_min ?? null,
        totalStayMax: t.total_stay_max ?? null,
        currency: t.currency ?? null,
        nights: t.nights ?? 1,
        rooms: t.rooms ?? 1,
        guests: t.guests ?? 1,
        priceStatus: t.price_status ?? 'unavailable',
        confidenceStatus: t.confidence_status ?? 'unknown',
        optionCount: t.option_count ?? 0,
        recommendedOptionId: t.recommended_option_id ?? null,
        recommendedOptionName: t.recommended_option_name ?? null,
        isRecommendedTier: t.is_recommended_tier ?? false,
        budgetFit: t.budget_fit ?? 'insufficient_evidence',
        isEstimated: t.is_estimated ?? true,
        explanation: t.explanation ?? '',
        assumptions: t.assumptions ?? [],
        bookingLinks: mapExternalLinks(t.booking_links),
      })),
      recommendedTier: content.accommodation?.recommended_tier ?? null,
      tierRecommendationReason:
        content.accommodation?.tier_recommendation_reason ?? null,
    },
    practicalInfo: {
      visa: content.practical_info?.visa ?? null,
      safety: content.practical_info?.safety ?? null,
      health: content.practical_info?.health ?? null,
      money: content.practical_info?.money ?? null,
      connectivity: content.practical_info?.connectivity ?? null,
      localCustoms: content.practical_info?.local_customs ?? null,
      bestTimeToVisit: content.practical_info?.best_time_to_visit ?? null,
      packing: content.practical_info?.packing ?? null,
      sourceIds: content.practical_info?.source_ids ?? [],
      evidenceRefs: mapEvidenceRefs(content.practical_info?.evidence_refs),
    },
    budget: {
      currency: content.budget?.currency ?? null,
      totalEstimate: content.budget?.total_estimate ?? null,
      verifiedSubtotal: content.budget?.verified_subtotal ?? null,
      estimatedSubtotal: content.budget?.estimated_subtotal ?? null,
      perPersonEstimate: content.budget?.per_person_estimate ?? null,
      breakdown: (content.budget?.breakdown ?? []).map((item) => ({
        category: item.category,
        amount: item.amount,
        amountMin: item.amount_min ?? null,
        amountMax: item.amount_max ?? null,
        currency: item.currency ?? content.budget?.currency ?? null,
        originalAmount: item.original_amount ?? null,
        originalCurrency: item.original_currency ?? null,
        convertedAmount: item.converted_amount ?? null,
        fxRate: item.fx_rate ?? null,
        fxRateDate: item.fx_rate_date ?? null,
        conversionStatus: item.conversion_status ?? null,
        scope: item.scope ?? 'one_time',
        isMissing: item.is_missing ?? false,
        note: item.note,
        pricingBasis: item.pricing_basis ?? null,
        unitAmount: item.unit_amount ?? null,
        nights: item.nights ?? null,
        rooms: item.rooms ?? null,
        travellers: item.travellers ?? null,
        priceSource: item.price_source ?? null,
        confidenceStatus: item.confidence_status ?? null,
        sourceUrl: item.source_url ?? null,
        sourceIds: item.source_ids ?? [],
        evidenceRefs: mapEvidenceRefs(item.evidence_refs),
        calculationLabel: item.calculation_label ?? null,
        assumptionNote: item.assumption_note ?? null,
      })),
      notes: content.budget?.notes ?? [],
      statedBudget: content.budget?.stated_budget
        ? {
            amount: content.budget.stated_budget.amount,
            currency: content.budget.stated_budget.currency,
            basis: content.budget.stated_budget.basis,
          }
        : null,
      withinBudget: content.budget?.within_budget ?? null,
      completenessStatus: content.budget?.completeness_status ?? 'partial',
      missingCategories: content.budget?.missing_categories ?? [],
      unpricedCategories: content.budget?.unpriced_categories ?? [],
      unconvertedCategories: content.budget?.unconverted_categories ?? [],
      hasStaleFx: content.budget?.has_stale_fx ?? false,
      fxDisclaimer: content.budget?.fx_disclaimer ?? null,
      remainingBudget: content.budget?.remaining_budget ?? null,
      shortfallAmount: content.budget?.shortfall_amount ?? null,
      accommodationEstimate: content.budget?.accommodation_estimate ?? null,
      accommodationEstimateMin: content.budget?.accommodation_estimate_min ?? null,
      accommodationEstimateMax: content.budget?.accommodation_estimate_max ?? null,
      budgetFit: content.budget?.budget_fit ?? 'insufficient_evidence',
      budgetFitExplanation: content.budget?.budget_fit_explanation ?? null,
      adjustmentSuggestions: content.budget?.adjustment_suggestions ?? [],
      assumptions: content.budget?.assumptions ?? [],
      nights: content.budget?.nights ?? null,
      rooms: content.budget?.rooms ?? null,
      travellers: content.budget?.travellers ?? null,
      unconvertedCurrencies: content.budget?.unconverted_currencies ?? {},
    },
    sources: (content.sources ?? []).map(mapEvidenceSource),
    evidenceRefs: mapEvidenceRefs(content.evidence_refs),
    destinationImage: mapImageMetadata(content.destination_image, dest),
    categoryStatuses: (content.category_statuses ?? []).map((c) => ({
      category: c.category,
      status: c.status,
      completeness: c.completeness ?? null,
      message: c.message ?? null,
      optionCount: c.option_count ?? 0,
      lastResearchedAt: c.last_researched_at ?? null,
      retryable: c.retryable ?? true,
      outdated: c.outdated ?? false,
      outdatedReason: c.outdated_reason ?? null,
      lastError: c.last_error ?? null,
    })),
    bookingSelectionNote: content.booking_selection_note ?? null,
    synthesisStatus: content.synthesis_status ?? 'complete',
    completenessStatus: content.completeness_status ?? 'complete',
    researchNotes: content.research_notes ?? [],
    lastResearchedAt: content.last_researched_at ?? null,
    destinationHierarchy: mapNormalizedLocation(content.destination_hierarchy),
    confirmedDestinations: content.confirmed_destinations ?? [],
    suggestedDestinations: (content.suggested_destinations ?? [])
      .map((s) => mapNormalizedLocation(s))
      .filter((s): s is NormalizedLocation => s !== null),
    requiresDestinationSpecificity:
      content.requires_destination_specificity ?? false,
    specificityMessage: content.specificity_message ?? null,
    destinationScopeMode: content.destination_scope_mode ?? 'auto',
    schemaVersion: content.schema_version ?? '1.0',
    pricingDisclaimer: content.pricing_disclaimer ?? '',
  };
}

export function mapResearchResponse(response: ApiResearchResponse): ResearchState {
  return {
    job: response.job ? mapResearchJob(response.job) : null,
    result: apiResearchToResult(response.result),
    activeJobs: (response.active_jobs ?? []).map(mapResearchJob),
    activeResultId: response.active_result_id ?? null,
    previousResultId: response.previous_result_id ?? null,
    outdatedCategories: response.outdated_categories ?? {},
    attractionSelections: (response.attraction_selections ?? []).map((item) => ({
      attractionId: item.attraction_id,
      name: item.name,
      category: item.category ?? null,
      state: item.state,
      matchedInResearch: item.matched_in_research,
      isUnconfirmed: item.is_unconfirmed,
      updatedAt: item.updated_at ?? null,
    })),
    operationOutcome: response.operation_outcome
      ? {
          status: response.operation_outcome.status,
          runType: response.operation_outcome.run_type ?? null,
          targetCategory: response.operation_outcome.target_category ?? null,
          completenessStatus: response.operation_outcome.completeness_status ?? null,
          preservedPreviousResult:
            response.operation_outcome.preserved_previous_result,
          reusedActiveJob: response.operation_outcome.reused_active_job,
          message: response.operation_outcome.message ?? null,
        }
      : null,
  };
}

export function isResearchActive(
  status: ResearchJobStatus | null | undefined
): boolean {
  return (
    status === 'pending' ||
    status === 'processing' ||
    status === 'retry_scheduled' ||
    status === 'rate_limited'
  );
}

export interface ResearchViewState {
  active: boolean;
  failed: boolean;
  hasResult: boolean;
}

export function researchViewState(research: ResearchState): ResearchViewState {
  const anyActive =
    isResearchActive(research.job?.status) ||
    (research.activeJobs ?? []).some((j) => isResearchActive(j.status));
  return {
    active: anyActive,
    failed: research.job?.status === 'failed' && !research.result,
    hasResult: research.result !== null,
  };
}

const RESEARCH_STATUS_LABELS: Record<ResearchJobStatus, string> = {
  pending: 'Preparing your research',
  processing: 'Researching your destination',
  retry_scheduled: 'Waiting to continue research',
  rate_limited: 'Research paused briefly by the provider',
  completed: 'Research complete',
  failed: 'Research could not finish',
};

export function researchStatusLabel(
  status: ResearchJobStatus | null | undefined
): string {
  return status ? RESEARCH_STATUS_LABELS[status] : 'Research not started';
}

export function isResearchOutdated(
  tripUpdatedAt: string | null,
  jobCreatedAt: string | null
): boolean {
  if (!tripUpdatedAt || !jobCreatedAt) {
    return false;
  }
  const tripTime = Date.parse(tripUpdatedAt);
  const jobTime = Date.parse(jobCreatedAt);
  if (Number.isNaN(tripTime) || Number.isNaN(jobTime)) {
    return false;
  }
  return tripTime > jobTime;
}

export function formatResearchMoney(
  amount: number | null,
  currency: string | null
): string | null {
  if (amount === null) {
    return null;
  }
  if (!currency || !/^[A-Z]{3}$/.test(currency)) {
    return `${Math.round(amount).toLocaleString()}`;
  }
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${Math.round(amount).toLocaleString()} ${currency}`;
  }
}

export function formatResearchDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return date.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function sourceCategoryLabel(category: ResearchSourceCategory): string {
  return SOURCE_CATEGORY_LABELS[category] ?? 'Source';
}

export function researchVerificationLabel(
  verification: ResearchVerification
): string {
  return VERIFICATION_LABELS[verification] ?? 'Unverified';
}

export function dataConfidenceLabel(confidence?: DataConfidence | string): string {
  if (!confidence) return 'Estimated';
  return CONFIDENCE_LABELS[confidence as DataConfidence] ?? 'Estimated';
}

const PRICE_STATUS_LABELS: Record<BookingPriceStatus, string> = {
  verified_offer: 'Verified offer',
  sourced_indicative: 'Indicative price',
  estimated: 'Estimated',
  unavailable: 'Price unavailable',
};

export function priceStatusLabel(status?: BookingPriceStatus | string | null): string {
  if (!status) return 'Estimated';
  return PRICE_STATUS_LABELS[status as BookingPriceStatus] ?? 'Estimated';
}

const FEASIBILITY_STATUS_LABELS: Record<TransportFeasibilityStatus, string> = {
  feasible: 'Feasible',
  multimodal_required: 'Multimodal required',
  seasonal_or_conditional: 'Seasonal / conditional',
  infeasible: 'Infeasible',
  unknown: 'Feasibility unknown',
};

export function feasibilityStatusLabel(
  status?: TransportFeasibilityStatus | string | null
): string | null {
  if (!status) return null;
  return (
    FEASIBILITY_STATUS_LABELS[status as TransportFeasibilityStatus] ??
    status.replace(/_/g, ' ')
  );
}

const ROUTE_SUPPORT_LABELS: Record<RouteSupportStatus, string> = {
  supported: 'Route supported',
  unverified: 'Route unverified',
  unavailable: 'Route unavailable',
};

export function routeSupportStatusLabel(
  status?: RouteSupportStatus | string | null
): string | null {
  if (!status) return null;
  return (
    ROUTE_SUPPORT_LABELS[status as RouteSupportStatus] ?? status.replace(/_/g, ' ')
  );
}

const SCHEDULE_STATUS_LABELS: Record<ScheduleStatus, string> = {
  verified: 'Schedule verified',
  unavailable: 'Schedule unavailable',
};

export function scheduleStatusLabel(
  status?: ScheduleStatus | string | null
): string | null {
  if (!status) return null;
  return (
    SCHEDULE_STATUS_LABELS[status as ScheduleStatus] ?? status.replace(/_/g, ' ')
  );
}

export function isResearchIncomplete(result: ResearchResult | null): boolean {
  return result?.synthesisStatus === 'incomplete';
}
