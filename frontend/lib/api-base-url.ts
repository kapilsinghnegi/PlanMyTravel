/**
 * API base URL resolution for browser calls.
 *
 * In production the browser must talk to the same origin (`/api/v1`) and let
 * the Next.js rewrite in `next.config.ts` proxy to the Render backend
 * server-side. That keeps guest-session cookies first-party under the
 * frontend origin instead of third-party cookies on the Render domain.
 * Local development falls back to calling the backend directly.
 */
export const LOCAL_API_BASE_URL = 'http://localhost:8000/api/v1';
export const PRODUCTION_API_BASE_URL = '/api/v1';

export function resolveApiBaseUrl(
  rawValue: string | undefined,
  nodeEnv: string | undefined = process.env.NODE_ENV
): string {
  const trimmed = rawValue?.trim().replace(/\/+$/, '');
  if (trimmed) {
    return trimmed;
  }
  return nodeEnv === 'production'
    ? PRODUCTION_API_BASE_URL
    : LOCAL_API_BASE_URL;
}

/**
 * Validate and normalize the server-only upstream API URL used by the
 * Next.js rewrite. Throws a clear configuration error when missing or
 * malformed so a misconfigured deployment fails at startup instead of
 * silently proxying to the wrong place.
 */
export function normalizeApiServerUrl(rawValue: string | undefined): string {
  const trimmed = rawValue?.trim();
  if (!trimmed) {
    throw new Error(
      'API_SERVER_URL is required: set it to the backend API base URL ' +
        'including /api/v1 on the server (e.g. ' +
        'https://<your-render-service>.onrender.com/api/v1 locally, ' +
        'http://localhost:8000/api/v1). See frontend/.env.example.'
    );
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error(
      'API_SERVER_URL must be a valid absolute http(s) URL including ' +
        '/api/v1 (e.g. https://<your-render-service>.onrender.com/api/v1).'
    );
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error(
      'API_SERVER_URL must use http or https and include the /api/v1 ' +
        'prefix (e.g. https://<your-render-service>.onrender.com/api/v1).'
    );
  }
  if (parsed.search || parsed.hash) {
    throw new Error(
      'API_SERVER_URL must not contain a query string or fragment; ' +
        'include only scheme, host, and the /api/v1 prefix.'
    );
  }

  const pathname = parsed.pathname.replace(/\/+$/, '');
  if (!pathname.endsWith('/api/v1')) {
    throw new Error(
      'API_SERVER_URL must include the /api/v1 prefix (e.g. ' +
        'https://<your-render-service>.onrender.com/api/v1).'
    );
  }

  return `${parsed.origin}${pathname}`;
}
