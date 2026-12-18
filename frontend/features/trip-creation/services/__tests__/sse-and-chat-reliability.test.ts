import { afterEach, describe, expect, it, vi } from 'vitest';

const getAuthenticatedBearerTokenMock = vi.hoisted(() => vi.fn());
const clearAuthTokenCacheMock = vi.hoisted(() => vi.fn());

vi.mock('@/lib/auth/client', () => ({
  getAuthenticatedBearerToken: getAuthenticatedBearerTokenMock,
  clearAuthTokenCache: clearAuthTokenCacheMock,
}));

import { shouldFallbackToNonStreaming } from '../../components/trip-workspace';
import {
  createSseParser,
  sendTripMessageStream,
  TripApiError,
  type SseEvent,
} from '../trip-api';

function makeStreamResponse(
  chunks: string[],
  headers?: Record<string, string>
): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return {
    ok: true,
    status: 200,
    headers: new Headers(headers),
    body: stream,
  } as unknown as Response;
}

function makeJsonResponse(
  status: number,
  body: Record<string, unknown>,
  headers?: Record<string, string>
): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers),
    json: vi.fn().mockResolvedValue(body),
  } as unknown as Response;
}

describe('createSseParser', () => {
  it('handles events split across arbitrary chunk boundaries', () => {
    const events: SseEvent[] = [];
    const parser = createSseParser((evt) => events.push(evt));

    const payload =
      'event: message.start\ndata: {"id":"1"}\n\n' +
      'event: message.delta\ndata: {"delta":"hi"}\n\n';
    for (const ch of payload) {
      parser.push(ch);
    }
    parser.flush();

    expect(events).toEqual([
      { event: 'message.start', data: '{"id":"1"}' },
      { event: 'message.delta', data: '{"delta":"hi"}' },
    ]);
  });

  it('handles multiple events in one chunk, multi-line data, comments, and CRLF framing', () => {
    const events: SseEvent[] = [];
    const parser = createSseParser((evt) => events.push(evt));

    parser.push(': keep-alive\r\n');
    parser.push(
      'event: custom\r\ndata: line1\r\ndata: line2\r\n\r\nevent: done\r\ndata: ok\r'
    );
    // Split \r and \n across chunks
    parser.push('\n\r\n');
    parser.flush();

    expect(events).toEqual([
      { event: 'custom', data: 'line1\nline2' },
      { event: 'done', data: 'ok' },
    ]);
  });

  it('flushes a final buffered event at EOF without trailing blank line', () => {
    const events: SseEvent[] = [];
    const parser = createSseParser((evt) => events.push(evt));

    parser.push('event: message.delta\ndata: {"delta":"tail"}');
    expect(events).toEqual([]);
    parser.flush();
    expect(events).toEqual([
      { event: 'message.delta', data: '{"delta":"tail"}' },
    ]);
  });
});

describe('sendTripMessageStream reliability', () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    getAuthenticatedBearerTokenMock.mockReset();
    clearAuthTokenCacheMock.mockReset();
    vi.restoreAllMocks();
  });

  it('parses event and data split across separate network chunks', async () => {
    global.fetch = vi
      .fn()
      .mockResolvedValue(
        makeStreamResponse([
          'event: message.start\n',
          'data: {"id":"m1","role":"assistant"}\n\n',
          'event: message.delta\n',
          'data: {"delta":"Hel',
          'lo"}\n\n',
          'event: message.completed\n',
          'data: {"id":"m1","content":"Hello","trip_state":{"trip":{"id":"t1","status":"collecting"},"messages":[]}}\n\n',
        ])
      );

    const deltas: string[] = [];
    const result = await sendTripMessageStream('t1', 'g1', 'hi', 'c1', {
      onDelta: (d) => deltas.push(d),
    });

    expect(deltas).toEqual(['Hello']);
    expect(result.trip.id).toBe('t1');
  });

  it('retries once after refreshing CSRF token on 403 csrf_validation_failed', async () => {
    getAuthenticatedBearerTokenMock.mockResolvedValue(null);
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        makeJsonResponse(403, {
          detail: 'CSRF validation failed',
          code: 'csrf_validation_failed',
        })
      )
      .mockResolvedValueOnce(
        makeJsonResponse(
          200,
          { active: true, guest_session_id: 'g1', csrf_token: 'fresh-csrf' },
          { 'x-csrf-token': 'fresh-csrf' }
        )
      )
      .mockResolvedValueOnce(
        makeStreamResponse([
          'event: message.completed\ndata: {"id":"m1","content":"ok","trip_state":{"trip":{"id":"t1","status":"collecting"},"messages":[]}}\n\n',
        ])
      );
    global.fetch = fetchMock;

    const result = await sendTripMessageStream('t1', 'g1', 'hi', 'c1');
    expect(result.trip.id).toBe('t1');
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const retryHeaders = fetchMock.mock.calls[2][1].headers as Record<
      string,
      string
    >;
    expect(retryHeaders['X-CSRF-Token']).toBe('fresh-csrf');
  });

  it('retries once after refreshing bearer token on 401', async () => {
    getAuthenticatedBearerTokenMock
      .mockResolvedValueOnce('stale-jwt')
      .mockResolvedValueOnce('fresh-jwt');
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        makeJsonResponse(401, {
          detail: 'Expired token',
          code: 'token_expired',
        })
      )
      .mockResolvedValueOnce(
        makeStreamResponse([
          'event: message.completed\ndata: {"id":"m1","content":"ok","trip_state":{"trip":{"id":"t1","status":"collecting"},"messages":[]}}\n\n',
        ])
      );
    global.fetch = fetchMock;

    const result = await sendTripMessageStream('t1', null, 'hi', 'c1');
    expect(result.trip.id).toBe('t1');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const retryHeaders = fetchMock.mock.calls[1][1].headers as Record<
      string,
      string
    >;
    expect(retryHeaders.Authorization).toBe('Bearer fresh-jwt');
  });

  it('does not retry on 429 or 400 errors', async () => {
    getAuthenticatedBearerTokenMock.mockResolvedValue(null);
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        makeJsonResponse(429, { detail: 'Rate limited', code: 'rate_limited' })
      );
    global.fetch = fetchMock;

    await expect(
      sendTripMessageStream('t1', 'g1', 'hi', 'c1')
    ).rejects.toMatchObject({ status: 429, code: 'rate_limited' });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const fetchMock400 = vi
      .fn()
      .mockResolvedValueOnce(
        makeJsonResponse(400, { detail: 'Bad request', code: 'bad_request' })
      );
    global.fetch = fetchMock400;

    await expect(
      sendTripMessageStream('t1', 'g1', 'hi', 'c1')
    ).rejects.toMatchObject({ status: 400 });
    expect(fetchMock400).toHaveBeenCalledTimes(1);
  });

  it('propagates abort cleanly without making a fetch call', async () => {
    const controller = new AbortController();
    controller.abort();
    const fetchMock = vi.fn();
    global.fetch = fetchMock;

    await expect(
      sendTripMessageStream('t1', 'g1', 'hi', 'c1', {
        signal: controller.signal,
      })
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('does not loop or retry on ambiguous network errors', async () => {
    getAuthenticatedBearerTokenMock.mockResolvedValue(null);
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    global.fetch = fetchMock;

    await expect(
      sendTripMessageStream('t1', 'g1', 'hi', 'c1')
    ).rejects.toBeInstanceOf(TypeError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe('shouldFallbackToNonStreaming', () => {
  it('blocks fallback on auth, CSRF, rate-limit, client, server, and structured stream errors', () => {
    expect(
      shouldFallbackToNonStreaming(new TripApiError('bad', 400), false)
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(new TripApiError('auth', 401), false)
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(
        new TripApiError('csrf', 403, 'csrf_validation_failed'),
        false
      )
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(new TripApiError('not found', 404), false)
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(new TripApiError('limit', 429), false)
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(
        new TripApiError('Quota reached', 500, 'ai_quota_exhausted'),
        false
      )
    ).toBe(false);
    expect(
      shouldFallbackToNonStreaming(new TripApiError('Incomplete', 500), false)
    ).toBe(false);
  });

  it('blocks fallback once stream chunks have started or on abort', () => {
    expect(shouldFallbackToNonStreaming(new TypeError('dropped'), true)).toBe(
      false
    );
    expect(
      shouldFallbackToNonStreaming(
        new DOMException('Aborted', 'AbortError'),
        false
      )
    ).toBe(false);
  });

  it('allows fallback only when ReadableStream is unsupported or pre-stream fetch fails', () => {
    expect(
      shouldFallbackToNonStreaming(
        new TripApiError('ReadableStream not supported', 0),
        false
      )
    ).toBe(true);
    expect(
      shouldFallbackToNonStreaming(new TypeError('Failed to fetch'), false)
    ).toBe(true);
  });
});
