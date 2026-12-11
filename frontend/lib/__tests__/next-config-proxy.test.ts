import { afterEach, describe, expect, it, vi } from 'vitest';

async function loadConfig() {
  vi.resetModules();
  const mod = await import('../../next.config');
  return mod.default;
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe('next.config.ts /api/v1 proxy rewrite', () => {
  it('rewrites /api/v1/:path* to API_SERVER_URL/:path* (no shell, trailing slash normalized)', async () => {
    vi.stubEnv('API_SERVER_URL', 'https://api.example.com/api/v1/');
    const config = await loadConfig();

    const rewrites =
      typeof config.rewrites === 'function'
        ? await config.rewrites()
        : config.rewrites;

    expect(rewrites).toEqual([
      {
        source: '/api/v1/:path*',
        destination: 'https://api.example.com/api/v1/:path*',
      },
    ]);
  });

  it('fails configuration clearly when API_SERVER_URL is missing', async () => {
    vi.stubEnv('API_SERVER_URL', '');
    await expect(loadConfig()).rejects.toThrow(/API_SERVER_URL is required/);
  });

  it('fails configuration clearly when API_SERVER_URL lacks the /api/v1 prefix', async () => {
    vi.stubEnv('API_SERVER_URL', 'https://api.example.com');
    await expect(loadConfig()).rejects.toThrow(
      /must include the \/api\/v1 prefix/
    );
  });

  it('preserves security headers and CSP (self + upstream origin) in production', async () => {
    vi.stubEnv('API_SERVER_URL', 'https://api.example.com/api/v1');
    vi.stubEnv('NODE_ENV', 'production');
    const config = await loadConfig();

    const headerResults =
      typeof config.headers === 'function'
        ? await config.headers()
        : config.headers;
    const headers = (headerResults ?? [])[0]?.headers ?? [];
    const byKey = new Map(headers.map((h) => [h.key, h.value]));

    expect(byKey.get('X-Content-Type-Options')).toBe('nosniff');
    expect(byKey.get('X-Frame-Options')).toBe('DENY');
    expect(byKey.get('Referrer-Policy')).toBe(
      'strict-origin-when-cross-origin'
    );
    expect(byKey.get('Strict-Transport-Security')).toContain(
      'max-age=31536000'
    );

    const csp = byKey.get('Content-Security-Policy') ?? '';
    expect(csp).toContain("connect-src 'self' https://api.example.com");
    expect(csp).toContain('https://*.neon.tech');
    expect(csp).toContain("default-src 'self'");
    expect(csp).not.toContain("'unsafe-eval'");
  });

  it('keeps development CSP behavior (unsafe-eval, no HSTS)', async () => {
    vi.stubEnv('API_SERVER_URL', 'http://localhost:8000/api/v1');
    vi.stubEnv('NODE_ENV', 'development');
    const config = await loadConfig();

    const headerResults =
      typeof config.headers === 'function'
        ? await config.headers()
        : config.headers;
    const headers = (headerResults ?? [])[0]?.headers ?? [];
    const byKey = new Map(headers.map((h) => [h.key, h.value]));

    expect(byKey.has('Strict-Transport-Security')).toBe(false);
    expect(byKey.get('Content-Security-Policy')).toContain("'unsafe-eval'");
    expect(byKey.get('Content-Security-Policy')).toContain(
      "connect-src 'self' http://localhost:8000"
    );
  });
});
