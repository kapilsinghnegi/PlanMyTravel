export type MessageRole = 'user' | 'assistant';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: Date;
  sources?: ResearchSource[];
  evidenceRefs?: EvidenceRef[];
}

export type FieldStatus = 'known' | 'inferred' | 'unknown' | 'confirmed';
export type FieldSource = 'user' | 'assistant';

export interface TripProfileField<T> {
  value: T | null;
  status: FieldStatus;
  source: FieldSource | null;
  updatedAt: Date;
}

export type BudgetPreference = 'low' | 'moderate' | 'high';

export interface BudgetValue {
  amount: number | null;
  currency: string | null;
  scope: 'per person' | 'total' | null;
  preference?: BudgetPreference | null;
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
  | 'booking'
  | 'review'
  | 'guide'
  | 'transport'
  | 'accommodation'
  | 'food'
  | 'safety'
  | 'other';

export type DataConfidence =
  'verified' | 'outdated_possible' | 'estimated' | 'unknown';

export type PriceScope =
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

export type BudgetCompleteness = 'complete' | 'partial' | 'incomplete';
export type BookingPriceStatus =
  'verified_offer' | 'sourced_indicative' | 'estimated' | 'unavailable';
export type BookingCategoryState =
  'completed' | 'partial' | 'failed' | 'skipped';

export type ResearchRunType = 'full' | 'category_retry';

export type ResearchCompletenessStatus =
  'pending' | 'running' | 'complete' | 'partial' | 'failed' | 'not_applicable';

export type AttractionUserState =
  'must_visit' | 'selected' | 'excluded' | 'recommended';

export interface CategoryResearchStatus {
  category: string;
  status: BookingCategoryState;
  completeness?: ResearchCompletenessStatus | null;
  message: string | null;
  optionCount: number;
  lastResearchedAt: string | null;
  retryable?: boolean;
  outdated?: boolean;
  outdatedReason?: string | null;
  lastError?: string | null;
}

export type AccommodationTier = 'budget' | 'midrange' | 'premium';

export type BudgetFitStatus =
  | 'within_budget'
  | 'estimated_within_budget'
  | 'near_budget'
  | 'over_budget'
  | 'incomplete_estimate'
  | 'conversion_unavailable'
  | 'stale_fx'
  | 'insufficient_evidence';

export type TaxesStatus = 'included' | 'excluded' | 'unknown';

export interface ExternalLink {
  label: string;
  url: string;
  provider: string;
  linkType: string;
  isExternal?: boolean;
  isSearchLink?: boolean;
  availabilityNote?: string | null;
}

export interface ImageMetadata {
  id?: string | null;
  entityType?: string | null;
  entityId?: string | null;
  imageUrl: string | null;
  imageSearchUrl: string | null;
  sourceName: string | null;
  sourceUrl: string | null;
  sourceDomain?: string | null;
  altText?: string | null;
  attribution: string | null;
  license: string | null;
  licenseUrl?: string | null;
  reuseStatus?: string | null;
  width?: number | null;
  height?: number | null;
  discoveredAt?: string | null;
  validatedAt?: string | null;
  imageStatus?: string | null;
  isPrimary?: boolean;
  candidates?: ImageMetadata[];
}

export type ResearchVerification = 'verified' | 'estimated' | 'unverified' | 'stale';

export type ResearchSynthesisStatus = 'complete' | 'incomplete';

export type EvidenceSourceType =
  | 'official_provider'
  | 'official_tourism'
  | 'booking_platform'
  | 'encyclopedia'
  | 'editorial_guide'
  | 'review_platform'
  | 'blog_or_social'
  | 'unknown';

export type EvidenceTrustLevel = 'high' | 'medium' | 'low' | 'unverified';

export type EvidenceClaimType =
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

export type EvidenceCoverageStatus =
  | 'verified'
  | 'estimated'
  | 'unverified'
  | 'unavailable';

export interface EvidenceRef {
  claimType: EvidenceClaimType;
  claimKey: string;
  claimText?: string | null;
  sourceId?: string | null;
  excerpt?: string | null;
  status: EvidenceCoverageStatus;
  trustLevel?: EvidenceTrustLevel;
  retrievedAt?: string | null;
  publishedAt?: string | null;
  citationNumber?: number | null;
  note?: string | null;
}

export interface ResearchSource {
  id: string;
  title: string;
  url: string;
  publisher?: string | null;
  domain: string;
  sourceType?: EvidenceSourceType;
  category: ResearchSourceCategory;
  trustLevel?: EvidenceTrustLevel;
  confidence: number;
  verification: ResearchVerification;
  retrievedAt: string;
  publishedAt?: string | null;
  section: string;
  contentHash?: string | null;
  citationNumber?: number | null;
}

export interface ResearchInsight {
  title: string;
  detail: string;
}

export type LocationType = 'country' | 'region' | 'city' | 'locality' | 'venue';
export type CoordinateSource =
  | 'user'
  | 'provider'
  | 'research_evidence'
  | 'unknown';
export type CoordinateConfidence = 'high' | 'medium' | 'low' | 'unknown';
export type DestinationScopeMode = 'auto' | 'multi_region' | 'country_wide';

export interface NormalizedLocation {
  name: string;
  normalizedName: string;
  rawText?: string | null;
  locationType: LocationType;
  countryCode?: string | null;
  countryName?: string | null;
  adminRegion?: string | null;
  city?: string | null;
  locality?: string | null;
  parentLocation?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource;
  coordinateConfidence?: CoordinateConfidence;
}

export interface ResearchAttraction {
  id?: string | null;
  name: string;
  category: string;
  description: string;
  location: string | null;
  geographicZone?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource | null;
  coordinateConfidence?: CoordinateConfidence | null;
  normalizedLocation?: NormalizedLocation | null;
  openingHours?: string | null;
  estimatedDuration: string | null;
  priceNote: string | null;
  priceAmount?: number | null;
  priceCurrency?: string | null;
  priceScope?: PriceScope;
  bestTime: string | null;
  isDayTrip?: boolean;
  rating?: number | null;
  reviewCount?: number | null;
  sourceIds: string[];
  sourceUrls?: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks?: ExternalLink[];
  image?: ImageMetadata | null;
  confidenceStatus?: DataConfidence;
}

export interface ResearchLocalExperience {
  id?: string | null;
  name: string;
  category: string;
  description: string;
  location?: string | null;
  geographicZone?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource | null;
  coordinateConfidence?: CoordinateConfidence | null;
  normalizedLocation?: NormalizedLocation | null;
  estimatedDuration?: string | null;
  priceNote: string | null;
  bestFor: string | null;
  isDayTrip?: boolean;
  rating?: number | null;
  reviewCount?: number | null;
  sourceIds: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks?: ExternalLink[];
  image?: ImageMetadata | null;
  confidenceStatus?: DataConfidence;
}

export interface ResearchRestaurant {
  id?: string | null;
  name: string;
  cuisine: string;
  area: string | null;
  geographicZone: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource | null;
  coordinateConfidence?: CoordinateConfidence | null;
  normalizedLocation?: NormalizedLocation | null;
  description: string;
  mealTypes: string[];
  priceNote: string | null;
  rating: number | null;
  reviewCount: number | null;
  sourceIds: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks: ExternalLink[];
  informationalLinks?: ExternalLink[];
  openingHours?: string | null;
  priceTier?: string | null;
  affordabilityStatus?: string | null;
  dietaryTags?: string[];
  image: ImageMetadata | null;
  confidenceStatus: DataConfidence;
}

export interface ResearchDayTrip {
  id?: string | null;
  name: string;
  region: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource | null;
  coordinateConfidence?: CoordinateConfidence | null;
  normalizedLocation?: NormalizedLocation | null;
  description: string;
  distanceNote: string | null;
  travelTimeNote: string | null;
  recommendedDuration: string | null;
  priceNote: string | null;
  highlights: string[];
  sourceIds: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks: ExternalLink[];
  informationalLinks?: ExternalLink[];
  openingHours?: string | null;
  priceTier?: string | null;
  affordabilityStatus?: string | null;
  dietaryTags?: string[];
  image: ImageMetadata | null;
  confidenceStatus: DataConfidence;
}

export type TransportFeasibilityStatus =
  | 'feasible'
  | 'multimodal_required'
  | 'seasonal_or_conditional'
  | 'infeasible'
  | 'unknown';

export type RouteSupportStatus = 'supported' | 'unverified' | 'unavailable';

export type ScheduleStatus = 'verified' | 'unavailable';

export interface RoadRoutingMetadata {
  providerId: string;
  sourceUrl: string;
  routingProfile?: string;
  origin?: string | null;
  destination?: string | null;
  estimatedDistance: number;
  distanceUnit: string;
  estimatedDuration: number;
  durationUnit: string;
  retrievedAt?: string;
  freshness?: string;
  reliability?: string;
  attribution?: string;
  caveats: string[];
}

export interface TransportSegment {
  origin?: string | null;
  destination?: string | null;
  mode: string;
  operator?: string | null;
  durationNote?: string | null;
  transferDetails?: string | null;
  scheduleStatus?: ScheduleStatus;
  priceAmount?: number | null;
  priceCurrency?: string | null;
  priceStatus?: BookingPriceStatus;
  roadRouting?: RoadRoutingMetadata | null;
  sourceIds?: string[];
  sourceUrls?: string[];
}

export interface ResearchTransportOption {
  mode: string;
  description: string;
  costEstimate: string | null;
  tips: string | null;
  feasibilityStatus?: TransportFeasibilityStatus;
  feasibilityNote?: string | null;
  sourceIds: string[];
  evidenceRefs?: EvidenceRef[];
}

export interface ResearchTransportRoute {
  id?: string | null;
  mode: string;
  departureLocation: string | null;
  arrivalLocation: string | null;
  originCode?: string | null;
  destinationCode?: string | null;
  operator: string | null;
  trainNumber?: string | null;
  departureTime?: string | null;
  arrivalTime?: string | null;
  durationNote: string | null;
  stops?: number | null;
  cabinOrClass?: string | null;
  priceNote: string | null;
  priceAmount: number | null;
  priceCurrency: string | null;
  priceScope: PriceScope;
  priceStatus?: BookingPriceStatus;
  feasibilityStatus?: TransportFeasibilityStatus;
  feasibilityNote?: string | null;
  routeSupportStatus?: RouteSupportStatus;
  scheduleStatus?: ScheduleStatus;
  segments?: TransportSegment[];
  roadRouting?: RoadRoutingMetadata | null;
  isSelected?: boolean;
  listingUrl: string | null;
  sourceIds: string[];
  sourceUrls?: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks: ExternalLink[];
  lastResearchedAt?: string | null;
  confidenceStatus: DataConfidence;
}

export interface ResearchTransferOption {
  id?: string | null;
  transferCategory?: string;
  name: string;
  provider?: string | null;
  route?: string | null;
  description: string;
  durationNote: string | null;
  priceNote: string | null;
  priceAmount?: number | null;
  priceCurrency?: string | null;
  priceScope?: PriceScope;
  priceStatus?: BookingPriceStatus;
  isApproximate?: boolean;
  sourceIds: string[];
  sourceUrls?: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks?: ExternalLink[];
  lastResearchedAt?: string | null;
}

export interface ResearchTransportation {
  overview: string;
  options: ResearchTransportOption[];
  routes?: ResearchTransportRoute[];
  transfers?: ResearchTransferOption[];
}

export interface ResearchAccommodationArea {
  name: string;
  description: string;
  priceRange: string | null;
  bestFor: string | null;
  sourceIds: string[];
  evidenceRefs?: EvidenceRef[];
  bookingLinks?: ExternalLink[];
}

export interface ResearchHotelOption {
  id?: string | null;
  name: string;
  area: string | null;
  address: string | null;
  latitude?: number | null;
  longitude?: number | null;
  coordinateSource?: CoordinateSource | null;
  coordinateConfidence?: CoordinateConfidence | null;
  normalizedLocation?: NormalizedLocation | null;
  accommodationType: string;
  description: string | null;
  amenities?: string[];
  roomInfo?: string | null;
  pricePerNight: number | null;
  currency: string | null;
  priceScope: PriceScope;
  pricingUnit?: string | null;
  sourceAmount?: number | null;
  sourceCurrency?: string | null;
  priceRangeMin?: number | null;
  priceRangeMax?: number | null;
  totalStayPrice?: number | null;
  totalStayPriceMin?: number | null;
  totalStayPriceMax?: number | null;
  nights?: number | null;
  priceStatus?: BookingPriceStatus;
  priceNote: string | null;
  taxesNote: string | null;
  taxesIncluded?: boolean | null;
  taxesStatus?: TaxesStatus;
  isStartingPrice?: boolean;
  checkinDate?: string | null;
  checkoutDate?: string | null;
  guests?: number | null;
  rooms?: number | null;
  tier?: AccommodationTier | null;
  budgetFit?: BudgetFitStatus | null;
  budgetFitNote?: string | null;
  rating: number | null;
  reviewCount: number | null;
  ratingSource?: string | null;
  provider: string | null;
  sourceName?: string | null;
  listingUrl: string | null;
  bookingLinks: ExternalLink[];
  image: ImageMetadata | null;
  lastCheckedAt: string | null;
  confidenceStatus: DataConfidence;
  matchesBudget: boolean | null;
  recommendationLabel?: string | null;
  rankScore?: number | null;
  isSelected?: boolean;
  sourceIds: string[];
  sourceUrls?: string[];
  evidenceRefs?: EvidenceRef[];
}

export interface AccommodationTierSummary {
  tier: AccommodationTier;
  label: string;
  nightlyMin?: number | null;
  nightlyMax?: number | null;
  totalStayMin?: number | null;
  totalStayMax?: number | null;
  currency?: string | null;
  nights: number;
  rooms: number;
  guests: number;
  priceStatus: BookingPriceStatus;
  confidenceStatus: DataConfidence;
  optionCount: number;
  recommendedOptionId?: string | null;
  recommendedOptionName?: string | null;
  isRecommendedTier: boolean;
  budgetFit: BudgetFitStatus;
  isEstimated: boolean;
  explanation: string;
  assumptions: string[];
  bookingLinks: ExternalLink[];
}

export interface ResearchAccommodation {
  overview: string;
  areas: ResearchAccommodationArea[];
  hotels?: ResearchHotelOption[];
  tiers?: AccommodationTierSummary[];
  recommendedTier?: AccommodationTier | null;
  tierRecommendationReason?: string | null;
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
  evidenceRefs?: EvidenceRef[];
}

export interface ResearchBudgetItem {
  category: string;
  amount: number | null;
  amountMin?: number | null;
  amountMax?: number | null;
  currency?: string | null;
  scope?: PriceScope;
  isMissing?: boolean;
  note: string | null;
  pricingBasis?: string | null;
  unitAmount?: number | null;
  nights?: number | null;
  rooms?: number | null;
  travellers?: number | null;
  priceSource?: string | null;
  confidenceStatus?: DataConfidence | null;
  sourceUrl?: string | null;
  sourceIds?: string[];
  evidenceRefs?: EvidenceRef[];
  calculationLabel?: string | null;
  assumptionNote?: string | null;
  originalAmount?: number | null;
  originalCurrency?: string | null;
  convertedAmount?: number | null;
  fxRate?: number | null;
  fxRateDate?: string | null;
  conversionStatus?: string | null;
}

export interface ResearchStatedBudget {
  amount: number;
  currency: string;
  basis: string | null;
}

export interface ResearchBudget {
  currency: string | null;
  totalEstimate: number | null;
  verifiedSubtotal?: number | null;
  estimatedSubtotal?: number | null;
  perPersonEstimate: number | null;
  breakdown: ResearchBudgetItem[];
  notes: string[];
  statedBudget: ResearchStatedBudget | null;
  withinBudget: boolean | null;
  completenessStatus?: BudgetCompleteness;
  missingCategories?: string[];
  unpricedCategories?: string[];
  unconvertedCategories?: string[];
  hasStaleFx?: boolean;
  fxDisclaimer?: string | null;
  remainingBudget?: number | null;
  shortfallAmount?: number | null;
  accommodationEstimate?: number | null;
  accommodationEstimateMin?: number | null;
  accommodationEstimateMax?: number | null;
  budgetFit?: BudgetFitStatus;
  budgetFitExplanation?: string | null;
  adjustmentSuggestions?: string[];
  assumptions?: string[];
  nights?: number | null;
  rooms?: number | null;
  travellers?: number | null;
  unconvertedCurrencies?: Record<string, number>;
}

export interface ResearchResult {
  destination: string;
  overview: string;
  highlights: string[];
  insights: ResearchInsight[];
  attractions: ResearchAttraction[];
  localExperiences: ResearchLocalExperience[];
  restaurants?: ResearchRestaurant[];
  dayTrips?: ResearchDayTrip[];
  transportation: ResearchTransportation;
  accommodation: ResearchAccommodation;
  practicalInfo: ResearchPracticalInfo;
  budget: ResearchBudget;
  sources: ResearchSource[];
  evidenceRefs?: EvidenceRef[];
  destinationImage?: ImageMetadata | null;
  categoryStatuses?: CategoryResearchStatus[];
  bookingSelectionNote?: string | null;
  synthesisStatus: ResearchSynthesisStatus;
  completenessStatus?: ResearchCompletenessStatus;
  researchNotes: string[];
  lastResearchedAt?: string | null;
  destinationHierarchy?: NormalizedLocation | null;
  confirmedDestinations?: string[];
  suggestedDestinations?: NormalizedLocation[];
  requiresDestinationSpecificity?: boolean;
  specificityMessage?: string | null;
  destinationScopeMode?: DestinationScopeMode;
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
  runType?: ResearchRunType;
  targetCategory?: string | null;
  completenessStatus?: ResearchCompletenessStatus;
  stages?: ResearchStage[];
  startedAt?: string | null;
  completedAt?: string | null;
  failureReason?: string | null;
  previousResultId?: string | null;
  idempotencyKey?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface AttractionSelectionStatus {
  attractionId: string;
  name: string;
  category?: string | null;
  state: AttractionUserState;
  matchedInResearch: boolean;
  isUnconfirmed: boolean;
  updatedAt?: string | null;
}

export interface ResearchOperationOutcome {
  status: 'completed' | 'partial' | 'failed' | 'running' | 'idle';
  runType?: ResearchRunType | null;
  targetCategory?: string | null;
  completenessStatus?: ResearchCompletenessStatus | null;
  preservedPreviousResult: boolean;
  reusedActiveJob: boolean;
  message?: string | null;
}

export interface ResearchState {
  job: ResearchJob | null;
  result: ResearchResult | null;
  activeJobs?: ResearchJob[];
  activeResultId?: string | null;
  previousResultId?: string | null;
  outdatedCategories?: Record<string, string>;
  attractionSelections?: AttractionSelectionStatus[];
  operationOutcome?: ResearchOperationOutcome | null;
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
  | 'budget'
  | 'bookings';

export type TripLifecycleStatus = 'active' | 'completed' | 'archived';

export type TripWorkspaceSection =
  | 'assistant'
  | 'research'
  | 'attractions'
  | 'itinerary'
  | 'budget'
  | 'bookings';

export interface TripSummary {
  id: string;
  ownerUserId?: string | null;
  guestSessionId: string | null;
  ownershipMode?: 'user' | 'guest';
  displayName: string;
  status:
    | 'collecting'
    | 'awaiting_confirmation'
    | 'collecting_optional'
    | 'confirmed'
    | 'ready_for_research';
  lifecycleStatus: TripLifecycleStatus;
  departureLocation: string | null;
  destination: string | null;
  travelDatesLabel: string | null;
  durationDays: number | null;
  travellers: number | null;
  budgetLabel: string | null;
  destinationImageUrl: string | null;
  hasResearch: boolean;
  hasItinerary: boolean;
  finalizedVersionNumber: number | null;
  createdAt: string;
  updatedAt: string;
}

export interface TripListResult {
  trips: TripSummary[];
  total: number;
  activeCount: number;
  olderCount: number;
}

export const WORKSPACE_VIEWS: WorkspaceView[] = [
  'overview',
  'research',
  'attractions',
  'itinerary',
  'budget',
  'bookings',
];

export const WORKSPACE_SECTIONS: TripWorkspaceSection[] = [
  'assistant',
  'research',
  'attractions',
  'itinerary',
  'budget',
  'bookings',
];

export function workspaceSectionFromView(
  view: WorkspaceView
): TripWorkspaceSection {
  return view === 'overview' ? 'assistant' : view;
}

export function sectionToWorkspaceView(section: string): WorkspaceView | null {
  switch (section) {
    case 'assistant':
      return 'overview';
    case 'research':
    case 'attractions':
    case 'itinerary':
    case 'budget':
    case 'bookings':
      return section;
    default:
      return null;
  }
}

export function workspaceViewFromSearch(search: string): WorkspaceView {
  const params = new URLSearchParams(search);
  const value = params.get('view');
  return WORKSPACE_VIEWS.includes(value as WorkspaceView)
    ? (value as WorkspaceView)
    : 'overview';
}

export function workspaceHref(
  view: WorkspaceView,
  tripId?: string | null
): string {
  if (tripId && tripId.trim()) {
    const section = workspaceSectionFromView(view);
    return `/trips/${encodeURIComponent(tripId.trim())}/${section}`;
  }
  return view === 'overview' ? '/trips/new' : `/trips/new?view=${view}`;
}

export function sanitizePostLoginRedirect(nextParam: string | null): string {
  if (!nextParam) return '/my-trips';
  const trimmed = nextParam.trim();
  if (
    !trimmed.startsWith('/') ||
    trimmed.startsWith('//') ||
    trimmed.startsWith('/login')
  ) {
    return '/my-trips';
  }
  return trimmed;
}
