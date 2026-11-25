import {
  clearAuthTokenCache,
  getAuthenticatedBearerToken,
} from '@/lib/auth/client';
import type {
  ApiClaimGuestTripsResponse,
  ApiCreateTripResponse,
  ApiDeleteTripResponse,
  ApiGuestTripsPreviewResponse,
  ApiMessage,
  ApiResearchJob,
  ApiResearchResponse,
  ApiTripLifecycleStatus,
  ApiTripListResponse,
  ApiTripState,
  ApiTripSummary,
  ApiUserProfile,
  RequirementsPatchPayload,
} from '../types/api';
import type {
  ApiActivityCreateRequest,
  ApiActivityMoveRequest,
  ApiActivityResponse,
  ApiActivityUpdateRequest,
  ApiApproveProposalResponse,
  ApiDayUpdateRequest,
  ApiItineraryComparison,
  ApiItineraryCreateRequest,
  ApiItineraryEditProposal,
  ApiItineraryExport,
  ApiItineraryJobResponse,
  ApiItineraryResponse,
  ApiItineraryUpdateRequest,
  ApiItineraryVersionSummary,
  ApiPublicationStatus,
  ApiSaveCheckpointRequest,
  ApiSaveCheckpointResponse,
  ItineraryJob,
} from '../types/itinerary';
import { mapItineraryJobResponse } from './itinerary-mapping';

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, '') ??
  'http://localhost:8000/api/v1';

const GUEST_SESSION_STORAGE_KEY = 'planmytravel:guest-session-id';
const TRIP_STORAGE_KEY = 'planmytravel:trip-id';
const REQUEST_TIMEOUT_MS = 75_000;
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export class TripApiError extends Error {
  readonly status: number;
  readonly code: string | null;

  constructor(message: string, status: number, code: string | null = null) {
    super(message);
    this.name = 'TripApiError';
    this.status = status;
    this.code = code;
  }
}

export function getStoredGuestSessionId(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const value = window.localStorage.getItem(GUEST_SESSION_STORAGE_KEY);
  if (!value) {
    return null;
  }
  if (!UUID_PATTERN.test(value)) {
    window.localStorage.removeItem(GUEST_SESSION_STORAGE_KEY);
    return null;
  }
  return value;
}

export function storeGuestSessionId(guestSessionId: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.localStorage.setItem(GUEST_SESSION_STORAGE_KEY, guestSessionId);
}

export function clearGuestSessionId(): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.localStorage.removeItem(GUEST_SESSION_STORAGE_KEY);
}

export function ensureGuestSessionId(): string {
  const existing = getStoredGuestSessionId();
  if (existing) {
    return existing;
  }
  const generated =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : '00000000-0000-4000-8000-000000000000'.replace(/[0]/g, () =>
          Math.floor(Math.random() * 16).toString(16)
        );
  storeGuestSessionId(generated);
  return generated;
}

export function getStoredTripId(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const value = window.sessionStorage.getItem(TRIP_STORAGE_KEY);
  if (!value) {
    return null;
  }
  if (!UUID_PATTERN.test(value)) {
    window.sessionStorage.removeItem(TRIP_STORAGE_KEY);
    return null;
  }
  return value;
}

export function storeTripId(tripId: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.setItem(TRIP_STORAGE_KEY, tripId);
}

export function clearStoredTripId(): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.removeItem(TRIP_STORAGE_KEY);
}

function isRetryableStatus(status: number): boolean {
  return status === 0 || status === 408 || status === 429 || status >= 500;
}

function errorMessageFromPayload(payload: unknown): string {
  if (typeof payload === 'object' && payload !== null && 'detail' in payload) {
    const detail = (payload as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) {
      return detail;
    }
  }
  return 'The travel assistant is temporarily unavailable. Please try again.';
}

async function parseError(response: Response): Promise<TripApiError> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  const code =
    typeof payload === 'object' && payload !== null && 'code' in payload
      ? String((payload as { code?: unknown }).code)
      : null;
  return new TripApiError(
    errorMessageFromPayload(payload),
    response.status,
    code
  );
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  guestSessionId?: string | null;
  authMode?: 'auto' | 'user' | 'guest';
  bearerToken?: string | null;
  retries?: number;
  signal?: AbortSignal;
}

async function resolveAuthHeaders(options: {
  guestSessionId?: string | null;
  authMode?: 'auto' | 'user' | 'guest';
  bearerToken?: string | null;
  forceRefresh?: boolean;
}): Promise<{ headers: Record<string, string>; usedBearer: boolean }> {
  const mode = options.authMode ?? 'auto';
  if (mode !== 'guest') {
    const token =
      options.bearerToken !== undefined && !options.forceRefresh
        ? options.bearerToken
        : await getAuthenticatedBearerToken(Boolean(options.forceRefresh));
    if (token) {
      return {
        headers: { Authorization: `Bearer ${token}` },
        usedBearer: true,
      };
    }
    if (mode === 'user') {
      throw new TripApiError(
        'Please sign in to continue.',
        401,
        'authentication_required'
      );
    }
  }

  const guestId =
    options.guestSessionId !== undefined
      ? options.guestSessionId
      : getStoredGuestSessionId();
  if (guestId) {
    return {
      headers: { 'X-Guest-Session-Id': guestId },
      usedBearer: false,
    };
  }
  return { headers: {}, usedBearer: false };
}

async function request<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const retries = options.retries ?? 0;
  let lastError: TripApiError | null = null;
  let refreshedJwt = false;
  let overrideBearerToken: string | null = null;

  for (let attempt = 0; attempt <= retries; attempt += 1) {
    if (options.signal?.aborted) {
      throw new TripApiError('Request aborted.', 0, 'aborted');
    }

    const controller = new AbortController();
    let timedOut = false;
    const timeout = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, REQUEST_TIMEOUT_MS);
    const onExternalAbort = () => controller.abort();
    options.signal?.addEventListener('abort', onExternalAbort, { once: true });

    try {
      const { headers: authHeaders, usedBearer } = await resolveAuthHeaders({
        guestSessionId: options.guestSessionId,
        authMode: options.authMode,
        bearerToken:
          overrideBearerToken !== null
            ? overrideBearerToken
            : options.bearerToken,
        forceRefresh: false,
      });

      const headers: Record<string, string> = {
        Accept: 'application/json',
        ...authHeaders,
      };
      if (options.body !== undefined) {
        headers['Content-Type'] = 'application/json';
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        method: options.method ?? 'GET',
        headers,
        body:
          options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: controller.signal,
        cache: 'no-store',
      });

      if (!response.ok) {
        const error = await parseError(response);
        lastError = error;
        if (error.status === 401 && usedBearer && !refreshedJwt) {
          refreshedJwt = true;
          const nextToken = await getAuthenticatedBearerToken(true);
          if (nextToken) {
            overrideBearerToken = nextToken;
            attempt -= 1;
            continue;
          }
          clearAuthTokenCache();
        }
        if (attempt < retries && isRetryableStatus(error.status)) {
          continue;
        }
        throw error;
      }

      if (response.status === 204) {
        return undefined as T;
      }

      return (await response.json()) as T;
    } catch (error) {
      if (options.signal?.aborted && !timedOut) {
        throw new TripApiError('Request aborted.', 0, 'aborted');
      }
      const normalized =
        error instanceof TripApiError
          ? error
          : new TripApiError(
              error instanceof DOMException && error.name === 'AbortError'
                ? 'The travel assistant took too long to respond. Please try again.'
                : 'Unable to reach the travel assistant. Please check your connection and try again.',
              0,
              'network_error'
            );
      lastError = normalized;
      if (attempt < retries && isRetryableStatus(normalized.status)) {
        continue;
      }
      throw normalized;
    } finally {
      clearTimeout(timeout);
      options.signal?.removeEventListener('abort', onExternalAbort);
    }
  }

  throw (
    lastError ?? new TripApiError('The travel assistant is unavailable.', 0)
  );
}

export async function getAuthenticatedUserProfile(
  bearerToken?: string | null
): Promise<ApiUserProfile> {
  return request<ApiUserProfile>('/auth/me', {
    authMode: 'user',
    bearerToken,
  });
}

export async function previewGuestTripsForClaim(
  guestSessionId?: string | null,
  bearerToken?: string | null
): Promise<ApiGuestTripsPreviewResponse> {
  return request<ApiGuestTripsPreviewResponse>('/auth/guest-trips/preview', {
    method: 'POST',
    authMode: 'user',
    bearerToken,
    body: { guest_session_id: guestSessionId },
  });
}

export async function claimGuestTrips(
  guestSessionId?: string | null,
  bearerToken?: string | null
): Promise<ApiClaimGuestTripsResponse> {
  return request<ApiClaimGuestTripsResponse>('/auth/claim-guest-trips', {
    method: 'POST',
    authMode: 'user',
    bearerToken,
    body: { guest_session_id: guestSessionId },
  });
}

export interface ListTripsOptions {
  lifecycle?: 'all' | 'active' | 'older' | 'completed' | 'archived';
  search?: string;
  sort?: 'updated_desc' | 'created_desc' | 'created_asc' | 'name_asc';
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export async function listTrips(
  guestSessionId?: string | null,
  options: ListTripsOptions = {}
): Promise<ApiTripListResponse> {
  const params = new URLSearchParams();
  if (options.lifecycle) params.set('lifecycle', options.lifecycle);
  if (options.search?.trim()) params.set('search', options.search.trim());
  if (options.sort) params.set('sort', options.sort);
  if (options.limit != null) params.set('limit', String(options.limit));
  if (options.offset != null) params.set('offset', String(options.offset));
  const query = params.toString();
  return request<ApiTripListResponse>(query ? `/trips?${query}` : '/trips', {
    guestSessionId,
    signal: options.signal,
  });
}

export async function updateTripLifecycle(
  tripId: string,
  guestSessionId: string | null | undefined,
  lifecycleStatus: ApiTripLifecycleStatus
): Promise<ApiTripSummary> {
  return request<ApiTripSummary>(`/trips/${tripId}/lifecycle`, {
    method: 'PATCH',
    guestSessionId,
    body: { lifecycle_status: lifecycleStatus },
  });
}

export async function deleteTrip(
  tripId: string,
  guestSessionId?: string | null
): Promise<ApiDeleteTripResponse> {
  return request<ApiDeleteTripResponse>(`/trips/${tripId}`, {
    method: 'DELETE',
    guestSessionId,
  });
}

export async function createTrip(
  guestSessionId: string | null
): Promise<ApiCreateTripResponse> {
  return request<ApiCreateTripResponse>('/trips', {
    method: 'POST',
    body: guestSessionId ? { guest_session_id: guestSessionId } : {},
  });
}

export async function getTrip(
  tripId: string,
  guestSessionId?: string | null,
  retries = 0,
  signal?: AbortSignal
): Promise<ApiTripState> {
  return request<ApiTripState>(`/trips/${tripId}`, {
    guestSessionId,
    retries,
    signal,
  });
}

export async function getMessages(
  tripId: string,
  guestSessionId?: string | null
): Promise<ApiMessage[]> {
  const response = await request<{ messages: ApiMessage[] }>(
    `/trips/${tripId}/messages`,
    { guestSessionId }
  );
  return response.messages;
}

export async function sendTripMessage(
  tripId: string,
  guestSessionId: string | null | undefined,
  content: string,
  clientMessageId: string
): Promise<ApiTripState> {
  return request<ApiTripState>(`/trips/${tripId}/messages`, {
    method: 'POST',
    guestSessionId,
    retries: 1,
    body: {
      content,
      client_message_id: clientMessageId,
    },
  });
}

export interface StreamMessageOptions {
  onStart?: (data: { id: string; role: string }) => void;
  onDelta?: (delta: string) => void;
  onCompleted?: (data: {
    id: string;
    content: string;
    trip_state: ApiTripState;
  }) => void;
  signal?: AbortSignal;
}

export async function sendTripMessageStream(
  tripId: string,
  guestSessionId: string | null | undefined,
  content: string,
  clientMessageId: string,
  options: StreamMessageOptions = {}
): Promise<ApiTripState> {
  const url = `${API_BASE_URL}/trips/${tripId}/messages/stream`;
  const { headers: initialAuthHeaders, usedBearer } = await resolveAuthHeaders({
    guestSessionId,
  });
  let authHeaders = initialAuthHeaders;

  let response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders,
    },
    body: JSON.stringify({
      content,
      client_message_id: clientMessageId,
    }),
    signal: options.signal,
  });

  if (response.status === 401 && usedBearer) {
    const refreshed = await getAuthenticatedBearerToken(true);
    if (refreshed) {
      authHeaders = { Authorization: `Bearer ${refreshed}` };
      response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders,
        },
        body: JSON.stringify({
          content,
          client_message_id: clientMessageId,
        }),
        signal: options.signal,
      });
    } else {
      clearAuthTokenCache();
    }
  }

  if (!response.ok) {
    const error = await parseError(response);
    throw error;
  }

  if (!response.body) {
    throw new TripApiError('ReadableStream not supported', 0);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finalState: ApiTripState | null = null;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      let currentEvent = 'message';
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) {
          currentEvent = 'message';
          continue;
        }

        if (trimmed.startsWith('event:')) {
          currentEvent = trimmed.replace(/^event:\s*/, '');
        } else if (trimmed.startsWith('data:')) {
          const jsonStr = trimmed.replace(/^data:\s*/, '');
          try {
            const data = JSON.parse(jsonStr);
            if (currentEvent === 'message.start') {
              options.onStart?.(data);
            } else if (currentEvent === 'message.delta') {
              options.onDelta?.(data.delta ?? '');
            } else if (currentEvent === 'message.completed') {
              finalState = data.trip_state as ApiTripState;
              options.onCompleted?.(data);
            } else if (currentEvent === 'message.error') {
              throw new TripApiError(
                data.error || 'Streaming error',
                500,
                data.code
              );
            }
          } catch (e) {
            if (e instanceof TripApiError) throw e;
          }
        }
      }
    }
  } finally {
    reader.releaseLock();
  }

  if (!finalState) {
    throw new TripApiError('Incomplete streaming response', 500);
  }

  return finalState;
}

export async function patchTripRequirements(
  tripId: string,
  guestSessionId: string | null | undefined,
  patch: RequirementsPatchPayload
): Promise<ApiTripState> {
  return request<ApiTripState>(`/trips/${tripId}/requirements`, {
    method: 'PATCH',
    guestSessionId,
    body: patch,
  });
}

export async function startResearch(
  tripId: string,
  guestSessionId?: string | null,
  idempotencyKey?: string
): Promise<ApiResearchJob> {
  return request<ApiResearchJob>(`/trips/${tripId}/research`, {
    method: 'POST',
    guestSessionId,
    body: idempotencyKey ? { idempotency_key: idempotencyKey } : undefined,
    retries: 1,
  });
}

export async function refreshResearch(
  tripId: string,
  guestSessionId?: string | null,
  idempotencyKey?: string
): Promise<ApiResearchJob> {
  return request<ApiResearchJob>(`/trips/${tripId}/research/refresh`, {
    method: 'POST',
    guestSessionId,
    body: idempotencyKey ? { idempotency_key: idempotencyKey } : undefined,
    retries: 1,
  });
}

export async function retryResearchCategory(
  tripId: string,
  guestSessionId: string | null | undefined,
  category: string,
  idempotencyKey?: string
): Promise<ApiResearchJob> {
  return request<ApiResearchJob>(
    `/trips/${tripId}/research/categories/${encodeURIComponent(category)}/retry`,
    {
      method: 'POST',
      guestSessionId,
      body: idempotencyKey ? { idempotency_key: idempotencyKey } : undefined,
      retries: 1,
    }
  );
}

export async function updateAttractionSelection(
  tripId: string,
  guestSessionId: string | null | undefined,
  payload: {
    attraction_id: string;
    name: string;
    category?: string | null;
    state: 'must_visit' | 'selected' | 'excluded' | 'recommended';
  }
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(
    `/trips/${tripId}/research/attractions/selection`,
    {
      method: 'PATCH',
      guestSessionId,
      body: payload,
    }
  );
}

export async function getLatestResearch(
  tripId: string,
  guestSessionId?: string | null,
  signal?: AbortSignal
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(`/trips/${tripId}/research`, {
    guestSessionId,
    signal,
  });
}

export async function getResearch(
  tripId: string,
  researchId: string,
  guestSessionId?: string | null
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(
    `/trips/${tripId}/research/${researchId}`,
    { guestSessionId }
  );
}

export async function selectResearchBookingOption(
  tripId: string,
  guestSessionId: string | null | undefined,
  payload: { hotel_id?: string | null; route_id?: string | null }
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(`/trips/${tripId}/research/selection`, {
    method: 'PATCH',
    guestSessionId,
    body: payload,
  });
}

export async function getActiveItinerary(
  tripId: string,
  guestSessionId?: string | null,
  signal?: AbortSignal
): Promise<ApiItineraryResponse | null> {
  return request<ApiItineraryResponse | null>(
    `/trips/${tripId}/itineraries/active`,
    { guestSessionId, signal }
  );
}

export async function listItineraryVersions(
  tripId: string,
  guestSessionId?: string | null,
  signal?: AbortSignal
): Promise<ApiItineraryVersionSummary[]> {
  return request<ApiItineraryVersionSummary[]>(`/trips/${tripId}/itineraries`, {
    guestSessionId,
    signal,
  });
}

export async function getItinerary(
  tripId: string,
  itineraryId: string,
  guestSessionId?: string | null
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}`,
    { guestSessionId }
  );
}

export async function createItinerary(
  tripId: string,
  guestSessionId: string | null | undefined,
  payload: ApiItineraryCreateRequest
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(`/trips/${tripId}/itineraries`, {
    method: 'POST',
    guestSessionId,
    body: payload,
  });
}

export async function updateItinerary(
  tripId: string,
  itineraryId: string,
  guestSessionId: string | null | undefined,
  payload: ApiItineraryUpdateRequest
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}`,
    {
      method: 'PATCH',
      guestSessionId,
      body: payload,
    }
  );
}

export async function addItineraryActivity(
  tripId: string,
  itineraryId: string,
  dayNumber: number,
  guestSessionId: string | null | undefined,
  payload: ApiActivityCreateRequest
): Promise<ApiActivityResponse> {
  return request<ApiActivityResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/days/${dayNumber}/activities`,
    {
      method: 'POST',
      guestSessionId,
      body: payload,
    }
  );
}

export async function updateItineraryActivity(
  tripId: string,
  itineraryId: string,
  activityId: string,
  guestSessionId: string | null | undefined,
  payload: ApiActivityUpdateRequest
): Promise<ApiActivityResponse> {
  return request<ApiActivityResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/activities/${activityId}`,
    {
      method: 'PATCH',
      guestSessionId,
      body: payload,
    }
  );
}

export async function deleteItineraryActivity(
  tripId: string,
  itineraryId: string,
  activityId: string,
  guestSessionId?: string | null
): Promise<void> {
  return request<void>(
    `/trips/${tripId}/itineraries/${itineraryId}/activities/${activityId}`,
    {
      method: 'DELETE',
      guestSessionId,
    }
  );
}

export async function reorderItineraryActivities(
  tripId: string,
  itineraryId: string,
  dayNumber: number,
  guestSessionId: string | null | undefined,
  activityIds: string[],
  expectedVersionNumber?: number | null
): Promise<ApiActivityResponse[]> {
  return request<ApiActivityResponse[]>(
    `/trips/${tripId}/itineraries/${itineraryId}/days/${dayNumber}/reorder`,
    {
      method: 'POST',
      guestSessionId,
      body: {
        activity_ids: activityIds,
        ...(expectedVersionNumber != null
          ? { expected_version_number: expectedVersionNumber }
          : {}),
      },
    }
  );
}

export async function updateItineraryDay(
  tripId: string,
  itineraryId: string,
  dayNumber: number,
  guestSessionId: string | null | undefined,
  payload: ApiDayUpdateRequest
): Promise<void> {
  await request<unknown>(
    `/trips/${tripId}/itineraries/${itineraryId}/days/${dayNumber}`,
    {
      method: 'PATCH',
      guestSessionId,
      body: payload,
    }
  );
}

export async function moveItineraryActivity(
  tripId: string,
  itineraryId: string,
  activityId: string,
  guestSessionId: string | null | undefined,
  payload: ApiActivityMoveRequest
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/activities/${activityId}/move`,
    {
      method: 'POST',
      guestSessionId,
      body: payload,
    }
  );
}

export async function compareItineraryVersions(
  tripId: string,
  guestSessionId: string | null | undefined,
  baseId: string,
  targetId: string
): Promise<ApiItineraryComparison> {
  const query = new URLSearchParams({ base_id: baseId, target_id: targetId });
  return request<ApiItineraryComparison>(
    `/trips/${tripId}/itineraries/compare?${query.toString()}`,
    { guestSessionId }
  );
}

export async function saveItineraryCheckpoint(
  tripId: string,
  itineraryId: string,
  guestSessionId: string | null | undefined,
  payload: ApiSaveCheckpointRequest
): Promise<ApiSaveCheckpointResponse> {
  return request<ApiSaveCheckpointResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/save-checkpoint`,
    {
      method: 'POST',
      guestSessionId,
      body: payload,
    }
  );
}

export async function getItineraryPublicationStatus(
  tripId: string,
  guestSessionId?: string | null
): Promise<ApiPublicationStatus> {
  return request<ApiPublicationStatus>(
    `/trips/${tripId}/itineraries/publication-status`,
    { guestSessionId }
  );
}

export async function exportItineraryVersion(
  tripId: string,
  itineraryId: string,
  guestSessionId?: string | null
): Promise<ApiItineraryExport> {
  return request<ApiItineraryExport>(
    `/trips/${tripId}/itineraries/${itineraryId}/export`,
    { guestSessionId }
  );
}

export async function createItineraryCheckpoint(
  tripId: string,
  itineraryId: string,
  guestSessionId?: string | null,
  summary?: string | null,
  expectedVersionNumber?: number | null,
  idempotencyKey?: string | null
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/checkpoint`,
    {
      method: 'POST',
      guestSessionId,
      body: {
        summary: summary ?? null,
        expected_version_number: expectedVersionNumber ?? null,
        idempotency_key: idempotencyKey ?? null,
      },
    }
  );
}

export async function restoreItineraryVersion(
  tripId: string,
  sourceItineraryId: string,
  guestSessionId?: string | null,
  expectedActiveVersionNumber?: number | null,
  idempotencyKey?: string | null
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${sourceItineraryId}/restore`,
    {
      method: 'POST',
      guestSessionId,
      body: {
        expected_active_version_number: expectedActiveVersionNumber ?? null,
        idempotency_key: idempotencyKey ?? null,
      },
    }
  );
}

export async function finalizeItinerary(
  tripId: string,
  itineraryId: string,
  guestSessionId?: string | null,
  expectedVersionNumber?: number | null
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/finalize`,
    {
      method: 'POST',
      guestSessionId,
      body: { expected_version_number: expectedVersionNumber ?? null },
    }
  );
}

export async function reopenItinerary(
  tripId: string,
  itineraryId: string,
  guestSessionId?: string | null,
  expectedVersionNumber?: number | null
): Promise<ApiItineraryResponse> {
  return request<ApiItineraryResponse>(
    `/trips/${tripId}/itineraries/${itineraryId}/reopen`,
    {
      method: 'POST',
      guestSessionId,
      body: { expected_version_number: expectedVersionNumber ?? null },
    }
  );
}

export async function listItineraryProposals(
  tripId: string,
  guestSessionId?: string | null
): Promise<ApiItineraryEditProposal[]> {
  return request<ApiItineraryEditProposal[]>(
    `/trips/${tripId}/itineraries/proposals`,
    { guestSessionId }
  );
}

export async function getLatestItineraryProposal(
  tripId: string,
  guestSessionId?: string | null
): Promise<ApiItineraryEditProposal | null> {
  return request<ApiItineraryEditProposal | null>(
    `/trips/${tripId}/itineraries/proposals/latest`,
    { guestSessionId }
  );
}

export async function createItineraryProposal(
  tripId: string,
  guestSessionId: string | null | undefined,
  prompt: string,
  expectedVersionNumber?: number | null
): Promise<ApiItineraryEditProposal> {
  return request<ApiItineraryEditProposal>(
    `/trips/${tripId}/itineraries/proposals`,
    {
      method: 'POST',
      guestSessionId,
      body: {
        prompt,
        expected_version_number: expectedVersionNumber ?? null,
      },
    }
  );
}

export async function approveItineraryProposal(
  tripId: string,
  proposalId: string,
  guestSessionId?: string | null,
  expectedVersionNumber?: number | null,
  conflictResolutions?: Record<string, 'preserve_manual' | 'allow_ai'>,
  idempotencyKey?: string | null
): Promise<ApiApproveProposalResponse> {
  return request<ApiApproveProposalResponse>(
    `/trips/${tripId}/itineraries/proposals/${proposalId}/approve`,
    {
      method: 'POST',
      guestSessionId,
      body: {
        expected_version_number: expectedVersionNumber ?? null,
        conflict_resolutions: conflictResolutions ?? {},
        idempotency_key: idempotencyKey ?? null,
      },
    }
  );
}

export async function rejectItineraryProposal(
  tripId: string,
  proposalId: string,
  guestSessionId?: string | null
): Promise<ApiItineraryEditProposal> {
  return request<ApiItineraryEditProposal>(
    `/trips/${tripId}/itineraries/proposals/${proposalId}/reject`,
    {
      method: 'POST',
      guestSessionId,
    }
  );
}

export async function reviseItineraryProposal(
  tripId: string,
  proposalId: string,
  guestSessionId: string | null | undefined,
  feedback: string
): Promise<ApiItineraryEditProposal> {
  return request<ApiItineraryEditProposal>(
    `/trips/${tripId}/itineraries/proposals/${proposalId}/revise`,
    {
      method: 'POST',
      guestSessionId,
      body: { feedback },
    }
  );
}

export async function startItineraryGeneration(
  tripId: string,
  guestSessionId?: string | null
): Promise<ItineraryJob> {
  const response = await request<ApiItineraryJobResponse>(
    `/trips/${tripId}/itinerary-jobs`,
    {
      method: 'POST',
      guestSessionId,
    }
  );
  return mapItineraryJobResponse(response);
}

export async function getLatestItineraryJob(
  tripId: string,
  guestSessionId?: string | null,
  signal?: AbortSignal
): Promise<ItineraryJob | null> {
  const response = await request<ApiItineraryJobResponse | null>(
    `/trips/${tripId}/itinerary-jobs/latest`,
    {
      guestSessionId,
      signal,
    }
  );
  if (!response) {
    return null;
  }
  return mapItineraryJobResponse(response);
}

export async function submitAttractionReview(
  tripId: string,
  guestSessionId: string | null | undefined,
  jobId: string,
  selections: Record<string, string>
): Promise<ItineraryJob> {
  const response = await request<ApiItineraryJobResponse>(
    `/trips/${tripId}/itinerary-jobs/${jobId}/review`,
    {
      method: 'POST',
      guestSessionId,
      body: { selections },
    }
  );
  return mapItineraryJobResponse(response);
}

const SAFE_ERROR_MESSAGES: Record<string, string> = {
  ai_provider_not_configured:
    'The AI assistant is not configured yet. Add an AI provider API key in AI Provider Settings to enable it.',
  ai_quota_exhausted:
    'The AI assistant has reached its usage limit for now. Please try again later, or add your own provider key in AI Provider Settings.',
  ai_rate_limited:
    'The AI assistant is busy right now. Please try again in a moment.',
  ai_provider_unavailable:
    'The AI assistant is temporarily unavailable. Please try again shortly.',
  ai_response_failed:
    'The AI assistant returned an unexpected response. Please try again.',
  research_unavailable:
    'Research is temporarily unavailable. Your trip details are saved — please try again shortly.',
  configuration_error:
    'The service is not fully configured yet. Please try again later.',
  database_error:
    'The service is temporarily unavailable. Please try again shortly.',
};

export function userFacingApiError(error: unknown): string {
  if (error instanceof TripApiError) {
    if (error.code && SAFE_ERROR_MESSAGES[error.code]) {
      return SAFE_ERROR_MESSAGES[error.code];
    }
    if (error.status === 429) {
      return SAFE_ERROR_MESSAGES.ai_rate_limited;
    }
    if (error.status >= 500) {
      return SAFE_ERROR_MESSAGES.ai_provider_unavailable;
    }
    if (error.message.trim()) {
      return error.message;
    }
  }
  return 'Something went wrong. Please try again.';
}
