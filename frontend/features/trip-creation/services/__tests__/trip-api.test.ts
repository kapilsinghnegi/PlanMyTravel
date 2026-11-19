import { afterEach, describe, expect, it, vi } from 'vitest';
import { sendTripMessageStream, TripApiError } from '../trip-api';

describe('sendTripMessageStream', () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('streams deltas and returns completed trip state', async () => {
    const ssePayload = [
      'event: message.start\ndata: {"id": "msg-1", "role": "assistant"}\n\n',
      'event: message.delta\ndata: {"delta": "Hello "}\n\n',
      'event: message.delta\ndata: {"delta": "world!"}\n\n',
      'event: message.completed\ndata: {"id": "msg-1", "content": "Hello world!", "trip_state": {"trip": {"id": "t1", "status": "collecting"}, "messages": []}}\n\n',
    ].join('');

    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode(ssePayload));
        controller.close();
      },
    });

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      body: stream,
    });

    const deltas: string[] = [];
    const state = await sendTripMessageStream('t1', 'guest-1', 'hi', 'c1', {
      onDelta: (chunk) => deltas.push(chunk),
    });

    expect(deltas).toEqual(['Hello ', 'world!']);
    expect(state.trip.id).toBe('t1');
  });

  it('throws on message.error event', async () => {
    const ssePayload =
      'event: message.error\ndata: {"error": "Quota reached", "code": "ai_quota_exhausted"}\n\n';

    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode(ssePayload));
        controller.close();
      },
    });

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      body: stream,
    });

    await expect(
      sendTripMessageStream('t1', 'guest-1', 'hi', 'c1')
    ).rejects.toThrow(TripApiError);
  });
});
