import type {
  ApiPublicationStatus,
  Itinerary,
  ItineraryEditProposal,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';
import type {
  ResearchState,
  TripListResult,
} from '@/features/trip-creation/types';
import type { ApiTripState } from '@/features/trip-creation/types/api';

export interface CachedTripWorkspaceData {
  tripId: string;
  ownerKey: string;
  /** Backwards-compatible alias for cache key owner identifier. */
  guestSessionId: string;
  tripState: ApiTripState;
  research: ResearchState | null;
  itinerary: Itinerary | null;
  versions: ItineraryVersionSummary[];
  publicationStatus: ApiPublicationStatus | null;
  activeProposal: ItineraryEditProposal | null;
  updatedAt: number;
}

const workspaceCache = new Map<string, CachedTripWorkspaceData>();
const tripListCache = new Map<string, TripListResult>();

export function buildCacheOwnerKey(options: {
  userId?: string | null;
  guestSessionId?: string | null;
}): string {
  if (options.userId && options.userId.trim()) {
    return `user:${options.userId.trim()}`;
  }
  if (options.guestSessionId && options.guestSessionId.trim()) {
    return `guest:${options.guestSessionId.trim()}`;
  }
  return '';
}

function makeWorkspaceKey(ownerKey: string, tripId: string): string {
  return `${ownerKey}::${tripId}`;
}

export function getCachedTripWorkspace(
  ownerKey: string | null | undefined,
  tripId: string | null | undefined
): CachedTripWorkspaceData | null {
  if (!ownerKey || !tripId) {
    return null;
  }
  return workspaceCache.get(makeWorkspaceKey(ownerKey, tripId)) ?? null;
}

export function setCachedTripWorkspace(
  ownerKey: string,
  tripId: string,
  partial: Partial<
    Omit<
      CachedTripWorkspaceData,
      'tripId' | 'ownerKey' | 'guestSessionId' | 'updatedAt'
    >
  > & {
    tripState?: ApiTripState;
  }
): CachedTripWorkspaceData | null {
  if (!ownerKey || !tripId) {
    return null;
  }
  const key = makeWorkspaceKey(ownerKey, tripId);
  const existing = workspaceCache.get(key);
  const tripState = partial.tripState ?? existing?.tripState;
  if (!tripState) {
    return null;
  }
  const next: CachedTripWorkspaceData = {
    tripId,
    ownerKey,
    guestSessionId: ownerKey,
    tripState,
    research:
      partial.research !== undefined
        ? partial.research
        : (existing?.research ?? null),
    itinerary:
      partial.itinerary !== undefined
        ? partial.itinerary
        : (existing?.itinerary ?? null),
    versions:
      partial.versions !== undefined
        ? partial.versions
        : (existing?.versions ?? []),
    publicationStatus:
      partial.publicationStatus !== undefined
        ? partial.publicationStatus
        : (existing?.publicationStatus ?? null),
    activeProposal:
      partial.activeProposal !== undefined
        ? partial.activeProposal
        : (existing?.activeProposal ?? null),
    updatedAt: Date.now(),
  };
  workspaceCache.set(key, next);
  return next;
}

export function invalidateTripCache(
  ownerKey: string,
  tripId: string
): void {
  if (!ownerKey || !tripId) {
    return;
  }
  workspaceCache.delete(makeWorkspaceKey(ownerKey, tripId));
}

export function removeTripFromCache(
  ownerKey: string,
  tripId: string
): void {
  invalidateTripCache(ownerKey, tripId);
  const existingList = tripListCache.get(ownerKey);
  if (!existingList) {
    return;
  }
  const remaining = existingList.trips.filter((trip) => trip.id !== tripId);
  const activeCount = remaining.filter(
    (trip) => trip.lifecycleStatus === 'active'
  ).length;
  tripListCache.set(ownerKey, {
    trips: remaining,
    total: remaining.length,
    activeCount,
    olderCount: remaining.length - activeCount,
  });
}

export function getCachedTripList(
  ownerKey: string | null | undefined
): TripListResult | null {
  if (!ownerKey) {
    return null;
  }
  return tripListCache.get(ownerKey) ?? null;
}

export function setCachedTripList(
  ownerKey: string,
  result: TripListResult
): void {
  if (!ownerKey) {
    return;
  }
  tripListCache.set(ownerKey, result);
}

export function invalidateTripListCache(ownerKey: string): void {
  if (!ownerKey) {
    return;
  }
  tripListCache.delete(ownerKey);
}

export function clearAllTripCaches(): void {
  workspaceCache.clear();
  tripListCache.clear();
}

export function clearGuestSessionCaches(ownerKey?: string | null): void {
  if (!ownerKey) {
    clearAllTripCaches();
    return;
  }
  const prefix = `${ownerKey}::`;
  for (const key of workspaceCache.keys()) {
    if (key.startsWith(prefix)) {
      workspaceCache.delete(key);
    }
  }
  tripListCache.delete(ownerKey);
}
