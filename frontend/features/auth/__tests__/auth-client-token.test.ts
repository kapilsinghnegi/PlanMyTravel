import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { mockGetSession, mockToken } = vi.hoisted(() => ({
  mockGetSession: vi.fn(),
  mockToken: vi.fn(),
}));

vi.mock('@neondatabase/auth/next', () => ({
  createAuthClient: () => ({
    getSession: mockGetSession,
    token: mockToken,
    useSession: () => ({ data: null, isPending: false }),
  }),
}));

import {
  clearAuthTokenCache,
  getAuthenticatedBearerToken,
} from '@/lib/auth/client';

function makeFakeJwt(expSeconds: number): string {
  const header = Buffer.from(JSON.stringify({ alg: 'EdDSA' })).toString(
    'base64url'
  );
  const payload = Buffer.from(
    JSON.stringify({ sub: 'user-1', exp: expSeconds })
  ).toString('base64url');
  return `${header}.${payload}.fakesig`;
}

describe('getAuthenticatedBearerToken', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    clearAuthTokenCache();
    mockGetSession.mockReset();
    mockToken.mockReset();
    vi.stubGlobal('window', {});
  });

  afterEach(() => {
    global.fetch = originalFetch;
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('fetches /api/auth/token directly when session.token is opaque and authClient.token() is cache-hijacked', async () => {
    const jwt = makeFakeJwt(Math.floor(Date.now() / 1000) + 600);

    mockGetSession.mockResolvedValue({
      data: {
        user: { id: 'user-1', email: 'test@example.com' },
        session: { token: 'opaque-session-token-not-jwt' },
      },
      error: null,
    });
    // Simulates @neondatabase/auth getSession cache hook returning { session, user } instead of { token }
    mockToken.mockResolvedValue({
      data: {
        user: { id: 'user-1' },
        session: { token: 'opaque-session-token-not-jwt' },
      },
      error: null,
    });

    const fetchSpy = vi.fn().mockResolvedValue({
      ok: true,
      headers: new Headers(),
      json: async () => ({ token: jwt }),
    });
    global.fetch = fetchSpy;

    const resolved = await getAuthenticatedBearerToken();

    expect(resolved).toBe(jwt);
    expect(fetchSpy).toHaveBeenCalledWith(
      '/api/auth/token',
      expect.objectContaining({
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
      })
    );
  });

  it('falls back to /api/auth/get-session?disableCookieCache=true set-auth-jwt header when /token lacks a JWT', async () => {
    const jwt = makeFakeJwt(Math.floor(Date.now() / 1000) + 600);

    mockGetSession.mockResolvedValue({
      data: {
        user: { id: 'user-2', email: 'google@example.com' },
        session: { token: 'opaque-session-token' },
      },
      error: null,
    });
    mockToken.mockResolvedValue({ data: null, error: null });

    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 404,
        headers: new Headers(),
        json: async () => ({}),
      })
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers({ 'set-auth-jwt': jwt }),
        json: async () => ({
          user: { id: 'user-2' },
          session: { token: 'opaque-session-token' },
        }),
      });
    global.fetch = fetchSpy;

    const resolved = await getAuthenticatedBearerToken();

    expect(resolved).toBe(jwt);
    expect(fetchSpy).toHaveBeenNthCalledWith(
      2,
      '/api/auth/get-session?disableCookieCache=true',
      expect.objectContaining({
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
      })
    );
  });
});
