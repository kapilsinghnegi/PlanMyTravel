'use client';

import { createAuthClient } from '@neondatabase/auth/next';

export const authClient = createAuthClient();

interface CachedBearerToken {
  token: string;
  userId: string;
  expiresAtMs: number;
}

const TOKEN_REFRESH_MARGIN_MS = 30_000;
let cachedToken: CachedBearerToken | null = null;
let inFlightTokenPromise: Promise<string | null> | null = null;

function decodeJwtExpiryMs(token: string): number | null {
  const parts = token.split('.');
  if (parts.length !== 3 || !parts[1]) {
    return null;
  }
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=');
    const json =
      typeof atob === 'function'
        ? atob(padded)
        : Buffer.from(padded, 'base64').toString('utf8');
    const payload = JSON.parse(json) as { exp?: unknown };
    if (typeof payload.exp === 'number' && Number.isFinite(payload.exp)) {
      return payload.exp * 1000;
    }
  } catch {
    return null;
  }
  return null;
}

function isValidJwtFormat(value: unknown): value is string {
  return typeof value === 'string' && value.split('.').length === 3;
}

export function clearAuthTokenCache(): void {
  cachedToken = null;
  inFlightTokenPromise = null;
}

function extractJwtFromHeadersAndBody(
  response: Response,
  body: unknown
): string | null {
  const headerJwt = response.headers.get('set-auth-jwt');
  if (isValidJwtFormat(headerJwt)) {
    return headerJwt;
  }
  if (body && typeof body === 'object') {
    const record = body as { token?: unknown; session?: { token?: unknown } };
    if (isValidJwtFormat(record.token)) {
      return record.token;
    }
    if (isValidJwtFormat(record.session?.token)) {
      return record.session.token;
    }
  }
  return null;
}

async function fetchDirectAuthJwt(): Promise<string | null> {
  // Bypass @neondatabase/auth client's getSession cache hook, which intercepts
  // authClient.token() and returns cached { session, user } without hitting /token.
  const endpoints = [
    '/api/auth/token',
    '/api/auth/get-session?disableCookieCache=true',
  ];

  for (const endpoint of endpoints) {
    try {
      const response = await fetch(endpoint, {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
        headers: {
          Accept: 'application/json',
        },
      });
      if (!response.ok) {
        continue;
      }
      const body = await response.json().catch(() => null);
      const jwt = extractJwtFromHeadersAndBody(response, body);
      if (jwt) {
        return jwt;
      }
    } catch {
      // Try next endpoint
    }
  }

  return null;
}

export async function getAuthenticatedBearerToken(
  forceRefresh = false
): Promise<string | null> {
  if (typeof window === 'undefined') {
    return null;
  }

  let sessionRes: Awaited<ReturnType<typeof authClient.getSession>>;
  try {
    sessionRes = await authClient.getSession();
  } catch {
    clearAuthTokenCache();
    return null;
  }
  const user = sessionRes.data?.user ?? null;
  if (!user?.id) {
    clearAuthTokenCache();
    return null;
  }

  const now = Date.now();
  if (
    !forceRefresh &&
    cachedToken &&
    cachedToken.userId === user.id &&
    cachedToken.expiresAtMs - TOKEN_REFRESH_MARGIN_MS > now
  ) {
    return cachedToken.token;
  }

  const sessionToken = sessionRes.data?.session?.token;
  if (!forceRefresh && isValidJwtFormat(sessionToken)) {
    const expMs = decodeJwtExpiryMs(sessionToken) ?? now + 10 * 60 * 1000;
    cachedToken = {
      token: sessionToken,
      userId: user.id,
      expiresAtMs: expMs,
    };
    return sessionToken;
  }

  if (inFlightTokenPromise && !forceRefresh) {
    return inFlightTokenPromise;
  }

  inFlightTokenPromise = (async () => {
    try {
      const directJwt = await fetchDirectAuthJwt();
      if (isValidJwtFormat(directJwt)) {
        const expMs = decodeJwtExpiryMs(directJwt) ?? now + 10 * 60 * 1000;
        cachedToken = {
          token: directJwt,
          userId: user.id,
          expiresAtMs: expMs,
        };
        return directJwt;
      }

      const tokenRes = await authClient.token().catch(() => null);
      const sdkToken = tokenRes?.data?.token;
      if (isValidJwtFormat(sdkToken)) {
        const expMs = decodeJwtExpiryMs(sdkToken) ?? now + 10 * 60 * 1000;
        cachedToken = {
          token: sdkToken,
          userId: user.id,
          expiresAtMs: expMs,
        };
        return sdkToken;
      }

      clearAuthTokenCache();
      return null;
    } catch {
      clearAuthTokenCache();
      return null;
    } finally {
      inFlightTokenPromise = null;
    }
  })();

  return inFlightTokenPromise;
}
