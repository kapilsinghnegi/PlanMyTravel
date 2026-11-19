import type {
  ApiCreateTripResponse,
  ApiMessage,
  ApiResearchJob,
  ApiResearchResponse,
  ApiTripState,
  RequirementsPatchPayload,
} from '../types/api';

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
  return new TripApiError(errorMessageFromPayload(payload), response.status, code);
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH';
  body?: unknown;
  guestSessionId?: string | null;
  retries?: number;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const retries = options.retries ?? 0;
  let lastError: TripApiError | null = null;

  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

    try {
      const headers: Record<string, string> = { Accept: 'application/json' };
      if (options.body !== undefined) {
        headers['Content-Type'] = 'application/json';
      }
      if (options.guestSessionId) {
        headers['X-Guest-Session-Id'] = options.guestSessionId;
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        method: options.method ?? 'GET',
        headers,
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: controller.signal,
        cache: 'no-store',
      });

      if (!response.ok) {
        const error = await parseError(response);
        lastError = error;
        if (attempt < retries && isRetryableStatus(error.status)) {
          continue;
        }
        throw error;
      }

      return (await response.json()) as T;
    } catch (error) {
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
    }
  }

  throw lastError ?? new TripApiError('The travel assistant is unavailable.', 0);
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
  guestSessionId: string,
  retries = 0
): Promise<ApiTripState> {
  return request<ApiTripState>(`/trips/${tripId}`, {
    guestSessionId,
    retries,
  });
}

export async function getMessages(
  tripId: string,
  guestSessionId: string
): Promise<ApiMessage[]> {
  const response = await request<{ messages: ApiMessage[] }>(
    `/trips/${tripId}/messages`,
    { guestSessionId }
  );
  return response.messages;
}

export async function sendTripMessage(
  tripId: string,
  guestSessionId: string,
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
  onCompleted?: (data: { id: string; content: string; trip_state: ApiTripState }) => void;
  signal?: AbortSignal;
}

export async function sendTripMessageStream(
  tripId: string,
  guestSessionId: string,
  content: string,
  clientMessageId: string,
  options: StreamMessageOptions = {}
): Promise<ApiTripState> {
  const url = `${API_BASE_URL}/trips/${tripId}/messages/stream`;
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Guest-Session': guestSessionId,
    },
    body: JSON.stringify({
      content,
      client_message_id: clientMessageId,
    }),
    signal: options.signal,
  });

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
  guestSessionId: string,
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
  guestSessionId: string
): Promise<ApiResearchJob> {
  return request<ApiResearchJob>(`/trips/${tripId}/research`, {
    method: 'POST',
    guestSessionId,
    retries: 1,
  });
}

export async function getLatestResearch(
  tripId: string,
  guestSessionId: string
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(`/trips/${tripId}/research`, {
    guestSessionId,
  });
}

export async function getResearch(
  tripId: string,
  researchId: string,
  guestSessionId: string
): Promise<ApiResearchResponse> {
  return request<ApiResearchResponse>(
    `/trips/${tripId}/research/${researchId}`,
    { guestSessionId }
  );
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
