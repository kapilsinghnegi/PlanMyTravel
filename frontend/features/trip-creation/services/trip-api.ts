import { resolveApiBaseUrl } from '@/lib/api-base-url';
import {
  clearAuthTokenCache,
  getAuthenticatedBearerToken,
} from '@/lib/auth/client';
import type {
  ApiBookingReadiness,
  ApiBookingSyncResponse,
  ApiClaimGuestTripsResponse,
  ApiCreateBookingRequest,
  ApiCreateShareLinkResponse,
  ApiCreateTripResponse,
  ApiDeleteBookingResponse,
  ApiDeleteProviderKeyResponse,
  ApiDeleteTripResponse,
  ApiGuestTripsPreviewResponse,
  ApiMessage,
  ApiProviderMetadata,
  ApiProviderName,
  ApiProviderSettingsListResponse,
  ApiProviderValidationResponse,
  ApiResearchJob,
  ApiResearchResponse,
  ApiSaveProviderKeyRequest,
  ApiShareLink,
  ApiShareLinkListResponse,
  ApiSharedTripResponse,
  ApiTripBooking,
  ApiTripBookingsListResponse,
  ApiTripLifecycleStatus,
  ApiTripListResponse,
  ApiTripState,
  ApiTripSummary,
  ApiUpdateBookingRequest,
  ApiUserProfile,
  ApiValidateProviderKeyRequest,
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

// Production: same-origin '/api/v1' (proxied server-side by next.config.ts
// rewrites to API_SERVER_URL) so guest cookies are first-party. An explicit
// NEXT_PUBLIC_API_BASE_URL still wins when set.
const API_BASE_URL = resolveApiBaseUrl(process.env.NEXT_PUBLIC_API_BASE_URL);

const LEGACY_GUEST_SESSION_STORAGE_KEY = 'planmytravel:guest-session-id';
const TRIP_STORAGE_KEY = 'planmytravel:trip-id';
const REQUEST_TIMEOUT_MS = 75_000;
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const STATE_CHANGING_METHODS = new Set(['POST', 'PATCH', 'PUT', 'DELETE']);

let inMemoryGuestSessionId: string | null = null;
let inMemoryCsrfToken: string | null = null;

export interface GuestSessionStatus {
  active: boolean;
  guest_session_id: string | null;
  csrf_token: string | null;
  expires_at: string | null;
}

export class TripApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly details: Record<string, unknown> | null;

  constructor(
    message: string,
    status: number,
    code: string | null = null,
    details: Record<string, unknown> | null = null
  ) {
    super(message);
    this.name = 'TripApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function readCsrfCookie(): string | null {
  if (typeof document === 'undefined') {
    return null;
  }
  const cookies = document.cookie ? document.cookie.split(';') : [];
  for (const part of cookies) {
    const trimmed = part.trim();
    if (trimmed.startsWith('pmt_csrf=')) {
      const value = decodeURIComponent(trimmed.slice('pmt_csrf='.length));
      if (value) return value;
    }
  }
  return null;
}

function captureCsrfFromResponse(response: Response): void {
  const token = response.headers?.get?.('x-csrf-token');
  if (token && token.trim()) {
    inMemoryCsrfToken = token.trim();
  }
}

export function getStoredGuestSessionId(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  return inMemoryGuestSessionId;
}

export function storeGuestSessionId(guestSessionId: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  if (UUID_PATTERN.test(guestSessionId)) {
    inMemoryGuestSessionId = guestSessionId;
  }
}

export function clearGuestSessionId(): void {
  inMemoryGuestSessionId = null;
  inMemoryCsrfToken = null;
  if (typeof window !== 'undefined') {
    window.localStorage.removeItem(LEGACY_GUEST_SESSION_STORAGE_KEY);
  }
}

export function ensureGuestSessionId(): string {
  return inMemoryGuestSessionId ?? '';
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
  const details =
    typeof payload === 'object' &&
    payload !== null &&
    'details' in payload &&
    typeof (payload as { details?: unknown }).details === 'object' &&
    (payload as { details?: unknown }).details !== null
      ? ((payload as { details?: unknown }).details as Record<string, unknown>)
      : null;
  return new TripApiError(
    errorMessageFromPayload(payload),
    response.status,
    code,
    details
  );
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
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
  method?: string;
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

  const headers: Record<string, string> = {};
  const method = (options.method ?? 'GET').toUpperCase();
  if (STATE_CHANGING_METHODS.has(method)) {
    const csrf = inMemoryCsrfToken || readCsrfCookie();
    if (csrf) {
      headers['X-CSRF-Token'] = csrf;
    }
  }
  return { headers, usedBearer: false };
}

export async function getGuestSessionStatus(): Promise<GuestSessionStatus> {
  const legacyId =
    typeof window !== 'undefined'
      ? window.localStorage.getItem(LEGACY_GUEST_SESSION_STORAGE_KEY)
      : null;
  if (typeof window !== 'undefined' && legacyId !== null) {
    window.localStorage.removeItem(LEGACY_GUEST_SESSION_STORAGE_KEY);
  }

  try {
    const res = await fetch(`${API_BASE_URL}/auth/guest-session`, {
      method: 'GET',
      credentials: 'include',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    captureCsrfFromResponse(res);
    if (res.ok) {
      const data = (await res.json()) as GuestSessionStatus;
      if (data.active && data.guest_session_id) {
        inMemoryGuestSessionId = data.guest_session_id;
        if (data.csrf_token) {
          inMemoryCsrfToken = data.csrf_token;
        }
        return data;
      }
    }
  } catch {
    // Ignore transient errors and attempt legacy migration if applicable.
  }

  if (legacyId && UUID_PATTERN.test(legacyId)) {
    try {
      const migRes = await fetch(
        `${API_BASE_URL}/auth/guest-session/migrate`,
        {
          method: 'POST',
          credentials: 'include',
          cache: 'no-store',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ legacy_guest_session_id: legacyId }),
        }
      );
      captureCsrfFromResponse(migRes);
      if (migRes.ok) {
        const migrated = (await migRes.json()) as GuestSessionStatus;
        if (migrated.active && migrated.guest_session_id) {
          inMemoryGuestSessionId = migrated.guest_session_id;
          if (migrated.csrf_token) {
            inMemoryCsrfToken = migrated.csrf_token;
          }
          return migrated;
        }
      }
    } catch {
      // Migration disabled or ineligible; fall through cleanly.
    }
  }

  inMemoryGuestSessionId = null;
  inMemoryCsrfToken = null;
  return {
    active: false,
    guest_session_id: null,
    csrf_token: null,
    expires_at: null,
  };
}

export async function ensureServerGuestSession(): Promise<GuestSessionStatus> {
  const existing = await getGuestSessionStatus();
  if (existing.active) {
    return existing;
  }
  const response = await fetch(`${API_BASE_URL}/auth/guest-session`, {
    method: 'POST',
    credentials: 'include',
    cache: 'no-store',
    headers: { Accept: 'application/json' },
  });
  captureCsrfFromResponse(response);
  if (!response.ok) {
    throw await parseError(response);
  }
  const data = (await response.json()) as GuestSessionStatus;
  if (data.active && data.guest_session_id) {
    inMemoryGuestSessionId = data.guest_session_id;
    if (data.csrf_token) {
      inMemoryCsrfToken = data.csrf_token;
    }
  }
  return data;
}

export async function clearServerGuestSession(): Promise<void> {
  try {
    const csrf = inMemoryCsrfToken || readCsrfCookie();
    if (csrf) {
      await fetch(`${API_BASE_URL}/auth/guest-session`, {
        method: 'DELETE',
        credentials: 'include',
        cache: 'no-store',
        headers: {
          Accept: 'application/json',
          'X-CSRF-Token': csrf,
        },
      });
    }
  } catch {
    // Best-effort server revocation
  } finally {
    clearGuestSessionId();
  }
}

async function request<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const retries = options.retries ?? 0;
  let lastError: TripApiError | null = null;
  let refreshedJwt = false;
  let refreshedCsrf = false;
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
      const method = options.method ?? 'GET';
      const { headers: authHeaders, usedBearer } = await resolveAuthHeaders({
        guestSessionId: options.guestSessionId,
        authMode: options.authMode,
        bearerToken:
          overrideBearerToken !== null
            ? overrideBearerToken
            : options.bearerToken,
        forceRefresh: false,
        method,
      });

      const headers: Record<string, string> = {
        Accept: 'application/json',
        ...authHeaders,
      };
      if (options.body !== undefined) {
        headers['Content-Type'] = 'application/json';
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        method,
        credentials: 'include',
        headers,
        body:
          options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: controller.signal,
        cache: 'no-store',
      });
      captureCsrfFromResponse(response);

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
        if (
          error.status === 403 &&
          error.code === 'csrf_validation_failed' &&
          !usedBearer &&
          !refreshedCsrf
        ) {
          refreshedCsrf = true;
          const refreshedStatus = await getGuestSessionStatus();
          if (refreshedStatus.active && refreshedStatus.csrf_token) {
            attempt -= 1;
            continue;
          }
        }
        if (attempt < retries && isRetryableStatus(error.status)) {
          continue;
        }
        throw error;
      }

      if (response.status === 204) {
        return undefined as T;
      }

      const data = (await response.json()) as T;
      if (
        path === '/trips' &&
        method === 'POST' &&
        data &&
        typeof data === 'object' &&
        'trip' in data
      ) {
        const createdTrip = (
          data as { trip?: { guest_session_id?: string | null } }
        ).trip;
        if (createdTrip?.guest_session_id) {
          inMemoryGuestSessionId = createdTrip.guest_session_id;
        }
      }
      return data;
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
  _guestSessionId?: string | null,
  bearerToken?: string | null
): Promise<ApiGuestTripsPreviewResponse> {
  void _guestSessionId;
  return request<ApiGuestTripsPreviewResponse>('/auth/guest-trips/preview', {
    method: 'POST',
    authMode: 'user',
    bearerToken,
    body: {},
  });
}

export async function claimGuestTrips(
  _guestSessionId?: string | null,
  bearerToken?: string | null
): Promise<ApiClaimGuestTripsResponse> {
  void _guestSessionId;
  return request<ApiClaimGuestTripsResponse>('/auth/claim-guest-trips', {
    method: 'POST',
    authMode: 'user',
    bearerToken,
    body: {},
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
  _guestSessionId?: string | null
): Promise<ApiCreateTripResponse> {
  void _guestSessionId;
  return request<ApiCreateTripResponse>('/trips', {
    method: 'POST',
    body: {},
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

export interface SseEvent {
  event: string;
  data: string;
}

export function createSseParser(onEvent: (evt: SseEvent) => void): {
  push: (chunk: string) => void;
  flush: () => void;
} {
  let buffer = '';
  let currentEvent = 'message';
  let dataLines: string[] = [];

  const dispatch = () => {
    if (dataLines.length > 0) {
      onEvent({ event: currentEvent, data: dataLines.join('\n') });
    }
    currentEvent = 'message';
    dataLines = [];
  };

  const processLine = (rawLine: string) => {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine;
    if (line === '') {
      dispatch();
      return;
    }
    if (line.startsWith(':')) {
      return;
    }
    const colonIdx = line.indexOf(':');
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    const rawValue = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
    const value = rawValue.startsWith(' ') ? rawValue.slice(1) : rawValue;
    if (field === 'event') {
      currentEvent = value || 'message';
    } else if (field === 'data') {
      dataLines.push(value);
    }
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      let newlineIdx = buffer.search(/\r\n|\n|\r/);
      while (newlineIdx !== -1) {
        const line = buffer.slice(0, newlineIdx);
        if (buffer[newlineIdx] === '\r' && buffer[newlineIdx + 1] === '\n') {
          buffer = buffer.slice(newlineIdx + 2);
        } else {
          // If chunk ends right on '\r', wait for the next chunk to know whether '\n' follows.
          if (buffer[newlineIdx] === '\r' && newlineIdx === buffer.length - 1) {
            return;
          }
          buffer = buffer.slice(newlineIdx + 1);
        }
        processLine(line);
        newlineIdx = buffer.search(/\r\n|\n|\r/);
      }
    },
    flush() {
      if (buffer.length > 0) {
        const remaining = buffer;
        buffer = '';
        if (remaining.endsWith('\r')) {
          processLine(remaining.slice(0, -1));
        } else {
          processLine(remaining);
        }
      }
      dispatch();
    },
  };
}

export async function sendTripMessageStream(
  tripId: string,
  guestSessionId: string | null | undefined,
  content: string,
  clientMessageId: string,
  options: StreamMessageOptions = {}
): Promise<ApiTripState> {
  const url = `${API_BASE_URL}/trips/${tripId}/messages/stream`;
  const payload = JSON.stringify({
    content,
    client_message_id: clientMessageId,
  });

  let refreshedJwt = false;
  let refreshedCsrf = false;
  let overrideBearerToken: string | undefined;
  let response: Response | null = null;

  for (let attempt = 0; attempt < 3; attempt += 1) {
    if (options.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    const { headers: authHeaders, usedBearer } = await resolveAuthHeaders({
      guestSessionId,
      bearerToken: overrideBearerToken,
      forceRefresh: false,
      method: 'POST',
    });

    response = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...authHeaders,
      },
      body: payload,
      signal: options.signal,
    });
    captureCsrfFromResponse(response);

    if (response.ok) {
      break;
    }

    const error = await parseError(response);
    if (error.status === 401 && usedBearer && !refreshedJwt) {
      refreshedJwt = true;
      const nextToken = await getAuthenticatedBearerToken(true);
      if (nextToken) {
        overrideBearerToken = nextToken;
        continue;
      }
      clearAuthTokenCache();
      throw error;
    }
    if (
      error.status === 403 &&
      error.code === 'csrf_validation_failed' &&
      !usedBearer &&
      !refreshedCsrf
    ) {
      refreshedCsrf = true;
      const refreshedStatus = await getGuestSessionStatus();
      if (refreshedStatus.active && refreshedStatus.csrf_token) {
        continue;
      }
      throw error;
    }
    throw error;
  }

  if (!response || !response.ok) {
    throw new TripApiError('Streaming request failed', response?.status ?? 500);
  }

  if (!response.body) {
    throw new TripApiError('ReadableStream not supported', 0);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let finalState: ApiTripState | null = null;
  let streamError: TripApiError | null = null;

  const parser = createSseParser(({ event, data: rawData }) => {
    if (streamError) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(rawData) as Record<string, unknown>;
    } catch {
      return;
    }
    if (event === 'message.start') {
      options.onStart?.(parsed as unknown as { id: string; role: string });
    } else if (event === 'message.delta') {
      options.onDelta?.(typeof parsed.delta === 'string' ? parsed.delta : '');
    } else if (event === 'message.completed') {
      finalState = parsed.trip_state as ApiTripState;
      options.onCompleted?.(
        parsed as unknown as {
          id: string;
          content: string;
          trip_state: ApiTripState;
        }
      );
    } else if (event === 'message.error') {
      streamError = new TripApiError(
        typeof parsed.error === 'string' ? parsed.error : 'Streaming error',
        500,
        typeof parsed.code === 'string' ? parsed.code : undefined
      );
    }
  });

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        parser.push(decoder.decode());
        parser.flush();
        break;
      }
      parser.push(decoder.decode(value, { stream: true }));
      if (streamError) {
        throw streamError;
      }
    }
    if (streamError) {
      throw streamError;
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
  guestSessionId?: string | null,
  options?: {
    confirmedDestinations?: string[];
    destinationScopeMode?: 'auto' | 'multi_region' | 'country_wide';
    allowBroadItinerary?: boolean;
  }
): Promise<ItineraryJob> {
  const hasOptions = Boolean(
    options &&
      (options.confirmedDestinations !== undefined ||
        options.destinationScopeMode !== undefined ||
        options.allowBroadItinerary)
  );
  const response = await request<ApiItineraryJobResponse>(
    `/trips/${tripId}/itinerary-jobs`,
    {
      method: 'POST',
      guestSessionId,
      ...(hasOptions
        ? {
            body: {
              confirmed_destinations: options?.confirmedDestinations,
              destination_scope_mode: options?.destinationScopeMode,
              allow_broad_itinerary: options?.allowBroadItinerary ?? false,
            },
          }
        : {}),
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

function parseFilenameFromContentDisposition(
  headerValue: string | null,
  fallback: string
): string {
  if (!headerValue) {
    return fallback;
  }
  const quotedMatch = /filename="([^"]+)"/i.exec(headerValue);
  if (quotedMatch?.[1]) {
    return quotedMatch[1];
  }
  const plainMatch = /filename=([^;]+)/i.exec(headerValue);
  if (plainMatch?.[1]) {
    return plainMatch[1].trim();
  }
  return fallback;
}

export async function downloadTripPdf(
  tripId: string,
  options: {
    itineraryId?: string | null;
    guestSessionId?: string | null;
    signal?: AbortSignal;
  } = {}
): Promise<{ blob: Blob; filename: string }> {
  const query = options.itineraryId
    ? `?itinerary_id=${encodeURIComponent(options.itineraryId)}`
    : '';
  const path = `/trips/${tripId}/export/pdf${query}`;
  let refreshedJwt = false;
  let overrideBearerToken: string | null = null;

  for (let attempt = 0; attempt < 2; attempt += 1) {
    const { headers: authHeaders, usedBearer } = await resolveAuthHeaders({
      guestSessionId: options.guestSessionId,
      bearerToken: overrideBearerToken !== null ? overrideBearerToken : undefined,
      method: 'GET',
    });

    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'GET',
      credentials: 'include',
      cache: 'no-store',
      signal: options.signal,
      headers: {
        Accept: 'application/pdf',
        ...authHeaders,
      },
    });

    if (!response.ok) {
      const error = await parseError(response);
      if (error.status === 401 && usedBearer && !refreshedJwt) {
        refreshedJwt = true;
        const nextToken = await getAuthenticatedBearerToken(true);
        if (nextToken) {
          overrideBearerToken = nextToken;
          continue;
        }
        clearAuthTokenCache();
      }
      throw error;
    }

    const blob = await response.blob();
    const filename = parseFilenameFromContentDisposition(
      response.headers?.get?.('content-disposition') ?? null,
      'planmytravel-itinerary.pdf'
    );
    return { blob, filename };
  }

  throw new TripApiError('Could not download trip PDF.', 500);
}

export function triggerBrowserFileDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function createTripShareLink(
  tripId: string,
  payload: { label?: string | null; expires_in_hours?: number | null } = {}
): Promise<ApiCreateShareLinkResponse> {
  return request<ApiCreateShareLinkResponse>(`/trips/${tripId}/shares`, {
    method: 'POST',
    authMode: 'user',
    body: {
      label: payload.label ?? null,
      expires_in_hours: payload.expires_in_hours ?? null,
    },
  });
}

export async function listTripShareLinks(
  tripId: string
): Promise<ApiShareLinkListResponse> {
  return request<ApiShareLinkListResponse>(`/trips/${tripId}/shares`, {
    method: 'GET',
    authMode: 'user',
  });
}

export async function revokeTripShareLink(
  tripId: string,
  shareId: string
): Promise<ApiShareLink> {
  return request<ApiShareLink>(`/trips/${tripId}/shares/${shareId}`, {
    method: 'DELETE',
    authMode: 'user',
  });
}

export async function getSharedTrip(
  token: string,
  signal?: AbortSignal
): Promise<ApiSharedTripResponse> {
  const response = await fetch(
    `${API_BASE_URL}/shared-trips/${encodeURIComponent(token)}`,
    {
      method: 'GET',
      cache: 'no-store',
      signal,
      headers: {
        Accept: 'application/json',
      },
    }
  );
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as ApiSharedTripResponse;
}

export async function getProviderSettings(
  signal?: AbortSignal
): Promise<ApiProviderSettingsListResponse> {
  return request<ApiProviderSettingsListResponse>('/settings/providers', {
    method: 'GET',
    authMode: 'user',
    signal,
  });
}

export async function saveProviderKey(
  provider: ApiProviderName,
  payload: ApiSaveProviderKeyRequest
): Promise<ApiProviderMetadata> {
  return request<ApiProviderMetadata>(
    `/settings/providers/${encodeURIComponent(provider)}`,
    {
      method: 'PUT',
      authMode: 'user',
      body: payload,
    }
  );
}

export async function validateProviderKey(
  provider: ApiProviderName,
  payload?: ApiValidateProviderKeyRequest
): Promise<ApiProviderValidationResponse> {
  return request<ApiProviderValidationResponse>(
    `/settings/providers/${encodeURIComponent(provider)}/validate`,
    {
      method: 'POST',
      authMode: 'user',
      body: payload ?? undefined,
    }
  );
}

export async function deleteProviderKey(
  provider: ApiProviderName
): Promise<ApiDeleteProviderKeyResponse> {
  return request<ApiDeleteProviderKeyResponse>(
    `/settings/providers/${encodeURIComponent(provider)}`,
    {
      method: 'DELETE',
      authMode: 'user',
    }
  );
}

export async function listTripBookings(
  tripId: string,
  guestSessionId: string | null,
  signal?: AbortSignal
): Promise<ApiTripBookingsListResponse> {
  return request<ApiTripBookingsListResponse>(`/trips/${tripId}/bookings`, {
    method: 'GET',
    guestSessionId,
    signal,
  });
}

export async function syncTripBookings(
  tripId: string,
  guestSessionId: string | null
): Promise<ApiBookingSyncResponse> {
  return request<ApiBookingSyncResponse>(`/trips/${tripId}/bookings/sync`, {
    method: 'POST',
    guestSessionId,
  });
}

export async function createTripBooking(
  tripId: string,
  guestSessionId: string | null,
  payload: ApiCreateBookingRequest
): Promise<ApiTripBooking> {
  return request<ApiTripBooking>(`/trips/${tripId}/bookings`, {
    method: 'POST',
    guestSessionId,
    body: payload,
  });
}

export async function updateTripBooking(
  tripId: string,
  guestSessionId: string | null,
  bookingId: string,
  payload: ApiUpdateBookingRequest
): Promise<ApiTripBooking> {
  return request<ApiTripBooking>(`/trips/${tripId}/bookings/${bookingId}`, {
    method: 'PATCH',
    guestSessionId,
    body: payload,
  });
}

export async function deleteTripBooking(
  tripId: string,
  guestSessionId: string | null,
  bookingId: string
): Promise<ApiDeleteBookingResponse> {
  return request<ApiDeleteBookingResponse>(
    `/trips/${tripId}/bookings/${bookingId}`,
    {
      method: 'DELETE',
      guestSessionId,
    }
  );
}

export async function getTripBookingReadiness(
  tripId: string,
  guestSessionId: string | null,
  signal?: AbortSignal
): Promise<ApiBookingReadiness> {
  return request<ApiBookingReadiness>(`/trips/${tripId}/booking-readiness`, {
    method: 'GET',
    guestSessionId,
    signal,
  });
}

const SAFE_ERROR_MESSAGES: Record<string, string> = {
  ai_provider_not_configured:
    'The AI assistant is not configured yet. Add an AI provider API key in AI Provider Settings to enable it.',
  ai_quota_exhausted:
    'The AI assistant has reached its usage limit for now. Please try again later, or add your own provider key in AI Provider Settings.',
  ai_rate_limited:
    'The AI assistant is busy right now. Please try again in a moment.',
  rate_limit_exceeded:
    'You are sending requests too quickly. Please wait a moment and try again.',
  csrf_validation_failed:
    'Your session verification expired. Please refresh and try again.',
  ai_provider_unavailable:
    'The AI assistant is temporarily unavailable. Please try again shortly.',
  ai_response_failed:
    'The AI assistant returned an unexpected response. Please try again.',
  research_unavailable:
    'Research is temporarily unavailable. Your trip details are saved — please try again shortly.',
  configuration_error:
    'The service is not fully configured yet. Please try again later.',
  credential_encryption_error:
    'Personal API key storage is not configured on this server yet.',
  invalid_booking_url:
    'Booking URL must be a valid public http:// or https:// website address.',
  database_error:
    'The service is temporarily unavailable. Please try again shortly.',
  invalid_provider_key:
    'The submitted API key was rejected by the provider. Please verify it and try again.',
  provider_quota_exceeded:
    'This API key has reached its quota or billing limit.',
  provider_rate_limited:
    'The provider is temporarily rate-limiting verification requests. Please wait a moment and try again.',
  provider_validation_unavailable:
    'Could not reach the provider to verify this key right now. Please try again shortly.',
  user_groq_auth_failed:
    'Your configured Groq API key was rejected. Please update or remove it in AI Provider Settings.',
  user_groq_quota_exceeded:
    'Your configured Groq API key exceeded its daily quota. Update it in AI Provider Settings or wait for the reset.',
  user_groq_rate_limited:
    'Your configured Groq API key is temporarily rate-limited. Please try again shortly.',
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
